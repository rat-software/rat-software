from .. import app, db
from ..utils.access import study_access_required
from app.models import (Study, Answer, Question, Result, Participant, ClassifierResult,
                        ClassifierIndicator, participant_study, ResultAi, ResultChatbot, ResultAiSource, Serp,
                        ResultImage, AnalyticsEvent)
from .analysis_func import (get_result_stats, get_evaluation_stats, get_classifier_stats,
                           get_top_main_domains, get_answer_stats, convert_answer_stats_to_df,
                           classifier_rows_of_study)
from ..forms import ExportForm
from flask import request, render_template, send_file
from flask_security import login_required, current_user
import pandas as pd
from datetime import datetime
from io import BytesIO
from sqlalchemy import text, select
from decimal import Decimal
import math
import re
import json
import time
import xlsxwriter

# Sheets of the report, in this order: (key, sheet name).
SHEETS = [
    ('study_metadata', "Study Overview"),
    ('result_stats', "Result Stats"),
    ('evaluation_stats', "Evaluation Stats"),
    ('evaluation_breakdown', "Evaluation Breakdown"),
    ('answer_stats', "Answer Stats"),
    ('classifier_stats', "Classifier Stats"),
    ('top_domains_standard', "All Domains (Standard)"),
    ('top_domains_ai', "All Domains (AI Sources)"),
    ('assessments', "Assessments"),
    ('survey_answers', "Participant Surveys"),
    ('search_results', "Search Results"),
    ('serp_results_master', "SERP Results Master"),
    ('ai_results', "AI Overview Results"),
    ('chatbot_results', "Chatbot Results"),
    ('ai_sources', "AI Overview Sources"),
    ('image_results', "Image Results"),
    ('classifier_results', "Classifier Results"),
    ('classifier_indicators', "Classifier Indicators"),
    ('questions', "Questions"),
]

# Excel protection: a cell holds at most 32,767 characters.
MAX_CELL_TEXT = 30000
LLM_STATUS_VALUES = {'error_api', 'error_timeout', 'error_invalid_json', 'error_empty', 'in process'}


def classifier_rows_sql(table):
    """
    SQL for the IDs of the rows of ``table`` (classifier_result / classifier_indicator) that belong
    to :study_id: own study column, or pointing to a result of the study. Each path is an indexed
    lookup; the old ``WHERE ... OR r.study = .. OR ra.study = ..`` over six joins read the whole
    table of all studies.
    """
    paths = [('result', 'result'), ('result_ai', 'result_ai'), ('result_chatbot', 'result_chatbot'),
             ('result_ai_source', 'result_ai_source'), ('result_image', 'result_image')]
    parts = [f"SELECT id FROM {table} WHERE study = :study_id"]
    parts += [f"SELECT x.id FROM {table} x JOIN {target} t ON x.{column} = t.id WHERE t.study = :study_id"
              for column, target in paths]
    return "\n UNION ".join(parts)


def clean_llm_text(v):
    """Trim, cut texts that are too long for an Excel cell and strip a ```json fence."""
    v = v.strip()
    if len(v) > MAX_CELL_TEXT:
        v = v[:29900] + "... [Text truncated due to excessive length]"
    if v.startswith("```"):
        v = re.sub(r'^```[a-zA-Z]*\n?', '', v)
        v = re.sub(r'\n?```$', '', v).strip()
    return v


def json_object_in(v):
    """The JSON object in a text (whole text, else the first {...} block), or None."""
    try:
        parsed = json.loads(v)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        m = re.search(r'\{.*\}', v, re.DOTALL)
        if m:
            try:
                parsed = json.loads(m.group(0))
                if isinstance(parsed, dict):
                    return parsed
            except Exception:
                pass
    return None


def classifier_value_columns(val):
    """Classifier result value -> dict of columns (JSON keys, else Raw_Value)."""
    if not isinstance(val, str):
        return {'Raw_Value': val}
    v = clean_llm_text(val)
    parsed = json_object_in(v)
    return parsed if parsed is not None else {'Raw_Value': v}


def indicator_value_columns(val, indicator, task_expected_keys):
    """Classifier indicator value -> dict of columns; LLM answers keep only the keys the prompt asks for."""
    if not isinstance(val, str):
        return {'Raw_Value': val}
    v = val.strip()
    if len(v) > MAX_CELL_TEXT:
        v = v[:29900] + "... [Text truncated due to excessive length]"
    if v in LLM_STATUS_VALUES:
        return {'Raw_Value': v}
    v = clean_llm_text(v)
    parsed = json_object_in(v)
    if parsed is None:
        return {'Raw_Value': v}
    expected = task_expected_keys.get(str(indicator).replace("LLM_", ""), [])
    if not expected:
        return parsed
    filtered = {k: pv for k, pv in parsed.items() if str(k).lower() in expected}
    return filtered if filtered else {'Raw_Value': v}


def expected_llm_keys(llm_classifiers_json):
    """Display name of each active LLM task -> the JSON keys its prompt asks for (lower case)."""
    keys_by_task = {}
    if not llm_classifiers_json:
        return keys_by_task
    try:
        for task in json.loads(llm_classifiers_json):
            if not task.get('active', True):
                continue
            name, prompt = task.get('display_name'), task.get('prompt', '')
            if name and prompt:
                block = re.search(r'\{.*\}', prompt, re.DOTALL)
                if block:
                    keys = re.findall(r'"([a-zA-Z0-9_-]+)"\s*:', block.group(0))
                    if keys:
                        keys_by_task[name] = [k.lower() for k in keys]
    except Exception:
        pass
    return keys_by_task


def expand_value_column(df, value_columns):
    """Replace the 'Value' column by one 'Value_<key>' column per key of the parsed values."""
    if df.empty or 'Value' not in df.columns:
        return df
    try:
        parsed_df = pd.json_normalize(value_columns)
        parsed_df.index = df.index
        parsed_df = parsed_df.add_prefix('Value_')
        return pd.concat([df.drop(columns=['Value']), parsed_df], axis=1)
    except Exception:
        return df


def fill_serp_queries(df, serp_to_query, query_map):
    """
    SERP answers carry no query: take it from the SERP's results; SERPs without results get
    the study's first query (as before).
    """
    if df.empty:
        return df
    is_serp = df['Source Type'].astype(str).str.lower().str.contains('serp')
    if not is_serp.any():
        return df
    known = is_serp & df['Source ID'].isin(list(serp_to_query.keys()))
    if known.any():
        q_ids = df.loc[known, 'Source ID'].map(serp_to_query)
        df.loc[known, 'Query ID'] = q_ids
        df.loc[known, 'Keyword (Query)'] = q_ids.map(lambda q: query_map.get(q, ''))
    unknown = is_serp & ~known
    if unknown.any() and query_map:
        first = next(iter(query_map))
        df.loc[unknown, 'Query ID'] = first
        df.loc[unknown, 'Keyword (Query)'] = query_map[first]
    return df


def classifier_stats_to_df(classifier_stats_data):
    """
    get_classifier_stats() -> one row per classifier, source type, (JSON key) and value, with the
    count and its share within that classifier / source type / key.
    """
    rows = []
    for classifier, data in (classifier_stats_data or {}).items():
        for source_type, stats in (data.get('source_types') or {}).items():
            groups = [('', stats.get('raw_stats') or {})]
            groups += [(key, values) for key, values in (stats.get('keys') or {}).items()]
            for key, values in groups:
                total = sum(values.values())
                for value, count in values.items():
                    rows.append({
                        'Classifier': classifier,
                        'Source Type': source_type,
                        'Key': key,
                        'Value': value,
                        'Count': count,
                        'Percentage': f"{(count / total * 100) if total else 0:.2f}%",
                    })
    return pd.DataFrame(rows)


def format_domain_df(domain_data, data_key):
    """Top domains of get_top_main_domains() with readable share and average position."""
    if not domain_data or data_key not in domain_data:
        return pd.DataFrame()
    df = pd.DataFrame(domain_data[data_key])
    if df.empty:
        return pd.DataFrame()
    df['percentage'] = df['percentage'].apply(lambda x: f"{x:.2f}%")
    if 'avg_position' in df.columns:
        df['avg_position'] = df['avg_position'].apply(lambda x: f"{x:.2f}" if x is not None else 'N/A')
    df.rename(columns={'percentage': 'Share of Total', 'avg_position': 'Avg. Position'}, inplace=True)
    return df


def new_workbook(output):
    """
    Excel workbook for the report. Collected texts are written as plain text: a scraped title
    starting with "=" is not a formula, and URLs are not turned into hyperlinks (Excel allows
    only 65,530 per sheet, so large sheets got them only partly).
    """
    return xlsxwriter.Workbook(output, {
        'in_memory': True,
        'strings_to_formulas': False,
        'strings_to_urls': False,
        'default_date_format': 'yyyy-mm-dd hh:mm:ss',
    })


def _cell(value):
    """DataFrame value -> value xlsxwriter can write (missing values become empty cells)."""
    if value is None or value is pd.NaT:
        return None
    if isinstance(value, float):
        return None if math.isnan(value) or math.isinf(value) else value
    if isinstance(value, pd.Timestamp):
        return value.to_pydatetime()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (str, int, bool, datetime)):
        return value
    if hasattr(value, 'dtype') and hasattr(value, 'item'):    # numpy scalar
        return None if pd.isna(value) else _cell(value.item())
    return str(value)


def write_sheet(workbook, name, df, header_format):
    """
    Write a DataFrame row by row. pandas' DataFrame.to_excel formats every cell on its own
    and took about twice as long for the large classifier sheets.
    """
    sheet = workbook.add_worksheet(name)
    sheet.write_row(0, 0, [str(c) for c in df.columns], header_format)
    for i, row in enumerate(df.itertuples(index=False, name=None), start=1):
        sheet.write_row(i, 0, [_cell(v) for v in row])


class StudyReport:
    """
    Builds the sheets of the Excel report of one study. Everything is computed on first use only,
    so a sheet that is not exported costs nothing (the old export computed all statistics on
    every page view and again for the download).
    """

    def __init__(self, study):
        self.study = study
        self.id = study.id
        self._cache = {}

    def _cached(self, key, compute):
        if key not in self._cache:
            self._cache[key] = compute()
        return self._cache[key]

    def _rows(self, sql, params=None):
        return db.session.execute(text(sql), params or {'study_id': self.id}).all()

    def _exists(self, query):
        return query.first() is not None

    # --- shared lookups -------------------------------------------------------------------------

    @property
    def query_map(self):
        """Query ID -> query text."""
        return self._cached('query_map', lambda: dict(
            self._rows("SELECT id, query FROM query WHERE study = :study_id")))

    @property
    def serp_to_query(self):
        """SERP ID -> query ID (from the SERP's results)."""
        def compute():
            mapping = {}
            for r_serp, r_query in self._rows(
                    "SELECT serp, query FROM result WHERE study = :study_id AND serp IS NOT NULL"):
                if r_serp:
                    mapping[r_serp] = r_query
            return mapping
        return self._cached('serp_to_query', compute)

    @property
    def result_stats(self):
        return self._cached('result_stats', lambda: get_result_stats(self.study))

    @property
    def evaluation_stats(self):
        return self._cached('evaluation_stats', lambda: get_evaluation_stats(self.study))

    @property
    def classifier_stats(self):
        return self._cached('classifier_stats', lambda: get_classifier_stats(self.study))

    @property
    def answer_stats(self):
        return self._cached('answer_stats', lambda: get_answer_stats(self.study))

    @property
    def top_domains(self):
        return self._cached('top_domains', lambda: get_top_main_domains(self.study, limit=None))

    # --- which sheets have data (cheap existence checks only) ------------------------------------

    def _has_classifier_rows(self, model):
        return db.session.execute(
            select(classifier_rows_of_study(model, self.id).subquery()).limit(1)).first() is not None

    def available(self):
        study, sid = self.study, self.id
        answered = db.session.query(Answer.id).filter(Answer.study_id == sid, Answer.status == 1)
        if study.participants:
            answered = answered.filter(Answer.participant_id.isnot(None))
        has_survey = bool((study.pre_survey_json and study.pre_survey_json.strip() not in ['', '[]']) or
                          (study.post_survey_json and study.post_survey_json.strip() not in ['', '[]']))
        has_cr = self._has_classifier_rows(ClassifierResult)
        has_ci = self._has_classifier_rows(ClassifierIndicator)
        return {
            'study_metadata': True,
            'result_stats': True,
            'evaluation_stats': True,
            'evaluation_breakdown': bool(study.questions) and self._exists(answered.filter(Answer.resulttype.isnot(None))),
            'answer_stats': bool(study.questions) and self._exists(answered.filter(Answer.value.isnot(None))),
            'classifier_stats': bool(study.classifier) and not study.live_link_mode and (has_cr or has_ci),
            'top_domains_standard': self._exists(db.session.query(Result.id).filter(Result.study_id == sid, Result.main.isnot(None))),
            'top_domains_ai': self._exists(db.session.query(ResultAiSource.id).filter(ResultAiSource.study_id == sid, ResultAiSource.main.isnot(None))),
            'assessments': self._exists(db.session.query(Answer.id).filter(Answer.study_id == sid)),
            'survey_answers': has_survey,
            'search_results': self._exists(db.session.query(Result.id).filter(Result.study_id == sid)),
            'serp_results_master': self._exists(db.session.query(Serp.id).filter(Serp.study_id == sid)),
            'ai_results': self._exists(db.session.query(ResultAi.id).filter(ResultAi.study_id == sid)),
            'chatbot_results': self._exists(db.session.query(ResultChatbot.id).filter(ResultChatbot.study_id == sid)),
            'ai_sources': self._exists(db.session.query(ResultAiSource.id).filter(ResultAiSource.study_id == sid)),
            'image_results': self._exists(db.session.query(ResultImage.id).filter(ResultImage.study_id == sid)),
            'classifier_results': has_cr,
            'classifier_indicators': has_ci,
            'questions': self._exists(db.session.query(Question.id).filter(Question.study_id == sid)),
        }

    # --- analysis sheets ---------------------------------------------------------------------------

    def study_metadata(self):
        study = self.study
        return pd.DataFrame([
            {'Property': 'Study ID', 'Value': study.id},
            {'Property': 'Study Name', 'Value': study.name},
            {'Property': 'Description', 'Value': study.description or 'N/A'},
            {'Property': 'Task Description (shown to users)', 'Value': study.task or 'N/A'},
            {'Property': 'Study Introduction', 'Value': study.participant_description if study.show_description_after_join else 'Disabled'},
            {'Property': 'Live Link Mode', 'Value': 'Enabled' if study.live_link_mode else 'Disabled'},
            {'Property': 'Created At', 'Value': study.created_at.strftime('%Y-%m-%d %H:%M:%S') if study.created_at else 'N/A'},
        ])

    def result_stats_sheet(self):
        return pd.DataFrame(list((self.result_stats or {}).items()), columns=['Statistic', 'Value'])

    def evaluation_stats_sheet(self):
        stats = self.evaluation_stats or {}
        return pd.DataFrame([s for s in stats.items() if s[0] != 'breakdown'], columns=['Statistic', 'Value'])

    def evaluation_breakdown(self):
        stats = self.evaluation_stats
        return pd.DataFrame(stats['breakdown']) if stats and 'breakdown' in stats else pd.DataFrame()

    def answer_stats_sheet(self):
        return convert_answer_stats_to_df(self.answer_stats)

    def classifier_stats_sheet(self):
        return classifier_stats_to_df(self.classifier_stats)

    def top_domains_standard(self):
        return format_domain_df(self.top_domains, 'standard_results')

    def top_domains_ai(self):
        return format_domain_df(self.top_domains, 'ai_sources')

    # --- raw data sheets ----------------------------------------------------------------------------

    def assessments(self):
        """All answers (search results, SERPs, AI overviews, chatbots, images) with question and source."""
        has_participants = db.session.query(Participant.id).join(participant_study).filter(
            participant_study.c.study == self.id).first() is not None
        participant_col = "p.name AS participant_name," if has_participants else ""
        types_with_labels = "'true_false', 'likert_scale', 'multiple_choice', 'single_choice'"
        base_columns = f"""
            {participant_col}
            q.title AS question_title,
            q.position AS question_position,
            qt.name AS question_type,
            CASE WHEN qt.name IN ({types_with_labels}) THEN COALESCE(o.label, a.value) ELSE a.value END AS answer,
            COALESCE(a.status, 0) AS assessment_status,
            a.created_at
        """
        common_joins = """
            JOIN question q ON a.question = q.id
            LEFT JOIN participant p ON a.participant = p.id
            LEFT JOIN option o ON a.question = o.question AND a.value = o.value
            LEFT JOIN questiontype qt ON q.question_type = qt.id
        """
        blocks = [
            f"""SELECT qry.id, qry.query, 'Search Result', r.engine_text, r.title, r.position, NULL, r.main, r.url, r.id,
                       {base_columns}
                FROM answer a JOIN result r ON a.result = r.id LEFT JOIN query qry ON r.query = qry.id {common_joins}
                WHERE a.study = :study_id AND a.result IS NOT NULL AND a.result_serp IS NULL""",
            f"""SELECT NULL, NULL, COALESCE(a.result_type_text, 'SERP Result'), s.engine_text, 'SERP Layout', NULL,
                       COALESCE(s.page, 1), NULL, NULL, s.id, {base_columns}
                FROM answer a JOIN serp s ON a.result_serp = s.id {common_joins}
                WHERE a.study = :study_id""",
            f"""SELECT qry.id, qry.query, 'AI Overview', ra.engine_text, 'AI Answer', NULL, NULL, NULL, NULL, ra.id,
                       {base_columns}
                FROM answer a JOIN result_ai ra ON a.result_ai = ra.id LEFT JOIN query qry ON ra.query = qry.id {common_joins}
                WHERE a.study = :study_id""",
            f"""SELECT qry.id, qry.query, 'Chatbot', rc.engine_text, 'Chatbot Answer', NULL, NULL, NULL, NULL, rc.id,
                       {base_columns}
                FROM answer a JOIN result_chatbot rc ON a.result_chatbot = rc.id LEFT JOIN query qry ON rc.query = qry.id {common_joins}
                WHERE a.study = :study_id""",
            f"""SELECT qry.id, qry.query, 'Image Result', ri.engine_text, ri.title, ri.position, NULL, ri.source_name,
                       ri.source_url, ri.id, {base_columns}
                FROM answer a JOIN result_image ri ON a.result_image = ri.id LEFT JOIN query qry ON ri.query = qry.id {common_joins}
                WHERE a.study = :study_id""",
        ]
        # The first block names the columns for the whole UNION; column 10 is source_id, 12/13 the question position.
        blocks[0] = blocks[0].replace("SELECT qry.id, qry.query, 'Search Result', r.engine_text, r.title, r.position, NULL, r.main, r.url, r.id,",
                                      "SELECT qry.id AS query_id, qry.query AS query_string, 'Search Result' AS source_type, "
                                      "r.engine_text AS search_engine, r.title AS source_title, r.position AS source_position, "
                                      "NULL AS serp_page, r.main AS source_domain, r.url AS source_url, r.id AS source_id,", 1)
        sql = f"SELECT * FROM ({' UNION ALL '.join(blocks)}) AS combined ORDER BY source_id, question_position"
        labels = ['Query ID', 'Keyword (Query)', 'Source Type', 'Search Engine', 'Source Title', 'Source Position',
                  'SERP Page', 'Source Domain', 'Source URL', 'Source ID']
        if has_participants:
            labels.append('Participant Name')
        labels += ['Question', 'Question Position', 'Question Type', 'Answer', 'Status Code', 'Timestamp']
        df = pd.DataFrame.from_records(self._rows(sql), columns=labels).drop_duplicates()
        return fill_serp_queries(df, self.serp_to_query, self.query_map)

    def search_results(self):
        sql = """
            SELECT r.id, q.id, q.query, r.engine_text, r.title, r.description, r.url, r.main, r.position, r.ip, r.created_at
            FROM result r LEFT JOIN query q ON r.query = q.id
            WHERE r.study = :study_id
            ORDER BY q.id, r.position
        """
        labels = ['Result ID', 'Query ID', 'Keyword', 'Search Engine', 'Title', 'Description', 'URL', 'Main', 'Position', 'IP', 'Timestamp']
        return pd.DataFrame.from_records(self._rows(sql), columns=labels).drop_duplicates()

    def serp_results_master(self):
        rows = []
        query_map, serp_to_query = self.query_map, self.serp_to_query
        first_query = next(iter(query_map), None)
        for s_id, page, created_at, engine_text in self._rows(
                "SELECT id, page, created_at, engine_text FROM serp WHERE study = :study_id"):
            q_id = serp_to_query.get(s_id, None)
            keyword = query_map.get(q_id, '') if q_id else ''
            if not q_id and first_query is not None:
                q_id, keyword = first_query, query_map[first_query]
            rows.append({'Query ID': q_id, 'Keyword': keyword, 'Search Engine': engine_text,
                         'SERP Tracking ID': s_id, 'SERP Page': page, 'Timestamp': created_at})
        return pd.DataFrame(rows).drop_duplicates()

    def classifier_results(self):
        sql = f"""
            WITH rows AS ({classifier_rows_sql('classifier_result')})
            SELECT
                cr.id, c.display_name, cr.result, cr.result_ai, cr.result_chatbot, cr.result_ai_source, cr.result_image,
                CASE
                    WHEN cr.result IS NOT NULL THEN 'Organic Result'
                    WHEN cr.result_ai IS NOT NULL THEN 'AI Overview'
                    WHEN cr.result_chatbot IS NOT NULL THEN 'Chatbot'
                    WHEN cr.result_ai_source IS NOT NULL THEN 'AI Source'
                    WHEN cr.result_image IS NOT NULL THEN 'Image Result'
                    ELSE 'Unknown'
                END AS source_type,
                COALESCE(cr.result, cr.result_ai, cr.result_chatbot, cr.result_ai_source, cr.result_image) AS source_id,
                COALESCE(r.url, ras.url, ri.source_url),
                cr.value, cr.created_at
            FROM classifier_result cr
            JOIN rows ON rows.id = cr.id
            JOIN classifier c ON cr.classifier = c.id
            LEFT JOIN result r ON cr.result = r.id
            LEFT JOIN result_ai_source ras ON cr.result_ai_source = ras.id
            LEFT JOIN result_image ri ON cr.result_image = ri.id
            ORDER BY c.display_name, source_type, source_id, cr.id
        """
        labels = ['Classifier Result ID', 'Classifier', 'Result ID', 'Result AI', 'Result Chatbot', 'Result AI Source',
                  'Result Image', 'Source Type', 'Source ID', 'URL', 'Value', 'Timestamp']
        df = pd.DataFrame.from_records(self._rows(sql), columns=labels).drop_duplicates()
        if df.empty:
            return df
        return expand_value_column(df, [classifier_value_columns(v) for v in df['Value']])

    def classifier_indicators(self):
        sql = f"""
            WITH rows AS ({classifier_rows_sql('classifier_indicator')})
            SELECT
                ci.id, c.display_name, ci.result, ci.result_ai, ci.result_chatbot, ci.result_ai_source, ci.result_image,
                CASE
                    WHEN ci.result IS NOT NULL THEN 'Organic Result'
                    WHEN ci.result_ai IS NOT NULL THEN 'AI Overview'
                    WHEN ci.result_chatbot IS NOT NULL THEN 'Chatbot'
                    WHEN ci.result_ai_source IS NOT NULL THEN 'AI Source'
                    WHEN ci.result_image IS NOT NULL THEN 'Image Result'
                    ELSE 'Unknown'
                END AS source_type,
                COALESCE(ci.result, ci.result_ai, ci.result_chatbot, ci.result_ai_source, ci.result_image) AS source_id,
                COALESCE(r.url, ras.url, ri.source_url),
                ci.indicator, ci.value, ci.created_at
            FROM classifier_indicator ci
            JOIN rows ON rows.id = ci.id
            JOIN classifier c ON ci.classifier = c.id
            LEFT JOIN result r ON ci.result = r.id
            LEFT JOIN result_ai_source ras ON ci.result_ai_source = ras.id
            LEFT JOIN result_image ri ON ci.result_image = ri.id
            ORDER BY c.display_name, source_type, source_id, ci.id
        """
        labels = ['Indicator Result ID', 'Classifier Name', 'Result ID', 'Result AI', 'Result Chatbot', 'Result AI Source',
                  'Result Image', 'Source Type', 'Source ID', 'URL', 'Indicator Parameter', 'Value', 'Timestamp']
        df = pd.DataFrame.from_records(self._rows(sql), columns=labels).drop_duplicates()
        if df.empty:
            return df
        expected = expected_llm_keys(self.study.llm_classifiers_json)
        values = [indicator_value_columns(v, ind, expected)
                  for v, ind in zip(df['Value'], df['Indicator Parameter'].fillna(''))]
        return expand_value_column(df, values)

    def ai_results(self):
        sql = """
            SELECT ra.id, q.query, ra.engine_text, ra.answer, ra.created_at
            FROM result_ai ra JOIN query q ON ra.query = q.id
            WHERE ra.study = :study_id ORDER BY ra.created_at
        """
        return pd.DataFrame.from_records(self._rows(sql), columns=['AI Result ID', 'Keyword (Query)', 'Search Engine', 'Answer Text', 'Timestamp'])

    def chatbot_results(self):
        sql = """
            SELECT rc.id, q.query, rc.engine_text, rc.answer, rc.created_at
            FROM result_chatbot rc JOIN query q ON rc.query = q.id
            WHERE rc.study = :study_id ORDER BY rc.created_at
        """
        return pd.DataFrame.from_records(self._rows(sql), columns=['Chatbot Result ID', 'Keyword (Query)', 'Search Engine', 'Answer Text', 'Timestamp'])

    def ai_sources(self):
        sql = """
            SELECT ras.result_ai, ras.engine_text, ras.title, ras.description, ras.url, ras.position, ras.main
            FROM result_ai_source ras
            WHERE ras.study = :study_id ORDER BY ras.result_ai, ras.position
        """
        return pd.DataFrame.from_records(self._rows(sql), columns=['AI Result ID', 'Search Engine', 'Title', 'Description', 'URL', 'Position', 'Main'])

    def image_results(self):
        sql = """
            SELECT ri.id, q.query, ri.engine_text, ri.title, ri.source_name, ri.position, ri.source_url, ri.image_url, ri.created_at
            FROM result_image ri LEFT JOIN query q ON ri.query = q.id
            WHERE ri.study = :study_id ORDER BY ri.query, ri.position, ri.id
        """
        labels = ['Image Result ID', 'Keyword (Query)', 'Search Engine', 'Title', 'Source Domain', 'Position', 'Source URL', 'Image URL', 'Timestamp']
        return pd.DataFrame.from_records(self._rows(sql), columns=labels)

    def survey_answers(self):
        """Pre/post survey answers of the participants, one column per question."""
        study = self.study
        q_map = {}
        for prefix, blueprint in (("[PRE]", study.pre_survey_json), ("[POST]", study.post_survey_json)):
            if blueprint:
                try:
                    for q in json.loads(blueprint):
                        q_map[q['id']] = f"{prefix} {q['title']}"
                except Exception:
                    pass
        rows = []
        participants = db.session.query(Participant).join(participant_study).filter(participant_study.c.study == self.id).all()
        for p in participants:
            p_row = {'Participant ID': p.id, 'Participant Name': p.name}
            for answers_json in (p.pre_survey_answers, p.post_survey_answers):
                if answers_json:
                    try:
                        for q_id, val in json.loads(answers_json).get(str(self.id), {}).items():
                            if isinstance(val, list):
                                val = ", ".join(val)
                            p_row[q_map.get(q_id, q_id)] = val
                    except Exception:
                        pass
            rows.append(p_row)
        return pd.DataFrame(rows)

    def questions(self):
        return pd.read_sql_query(db.session.query(Question).filter(Question.study_id == self.id).statement,
                                 db.session.get_bind())

    def sheet(self, key):
        builders = {
            'study_metadata': self.study_metadata,
            'result_stats': self.result_stats_sheet,
            'evaluation_stats': self.evaluation_stats_sheet,
            'evaluation_breakdown': self.evaluation_breakdown,
            'answer_stats': self.answer_stats_sheet,
            'classifier_stats': self.classifier_stats_sheet,
            'top_domains_standard': self.top_domains_standard,
            'top_domains_ai': self.top_domains_ai,
            'assessments': self.assessments,
            'survey_answers': self.survey_answers,
            'search_results': self.search_results,
            'serp_results_master': self.serp_results_master,
            'ai_results': self.ai_results,
            'chatbot_results': self.chatbot_results,
            'ai_sources': self.ai_sources,
            'image_results': self.image_results,
            'classifier_results': self.classifier_results,
            'classifier_indicators': self.classifier_indicators,
            'questions': self.questions,
        }
        return builders[key]()


@app.route('/<id>/export', methods=['GET', 'POST'])
@login_required
@study_access_required()
def export(id):
    """
    Export page (GET: which sheets have data) and Excel download of the selected sheets (POST).
    Without a selection (e.g. an older form), all sheets with data are exported.
    """
    form = ExportForm()
    study = db.session.query(Study).filter(Study.id == id).first_or_404()
    report = StudyReport(study)
    available_data = report.available()

    if request.method == 'POST':
        selected = set(request.form.getlist('sheets')) or {key for key, _ in SHEETS}
        output = BytesIO()
        workbook = new_workbook(output)
        header_format = workbook.add_format({'bold': True, 'border': 1, 'align': 'center', 'valign': 'top'})
        started = time.perf_counter()
        for key, label in SHEETS:
            if key not in selected or not available_data.get(key, False):
                continue
            t = time.perf_counter()
            df = report.sheet(key)
            if not df.empty:
                write_sheet(workbook, label, df, header_format)
            app.logger.info("Export study %s: %s, %d rows, %.1f s", id, label, len(df), time.perf_counter() - t)
        workbook.close()
        output.seek(0)
        app.logger.info("Export study %s finished in %.1f s", id, time.perf_counter() - started)

        safe_study_name = re.sub(r'[^a-zA-Z0-9_\-]', '_', study.name)
        filename = f"study_{id}_{safe_study_name}_full_report_{datetime.now().strftime('%Y-%m-%d')}.xlsx"

        db.session.add(AnalyticsEvent(event_type='study_export', user_id=current_user.id, study_id=study.id))
        db.session.commit()
        return send_file(output, download_name=filename, as_attachment=True)

    return render_template('exports/assessment_export.html',
                           form=form,
                           id=id,
                           available_data=available_data,
                           sheets=SHEETS)
