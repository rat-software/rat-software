"""
Analysis Functions Module for the RAT Application.

This module provides data aggregation helper functions to calculate and structure 
various dashboard metrics, including scraping progress, participant evaluation states, 
LLM/classifier trends, top domain matrices, search engine overlap lists, 
and granular query tracking.
"""

from .. import app, db
from ..models import (Scraper, Answer, Result, ResultAi, ResultSource, 
                      ClassifierResult, ResultAiSource, ResultType, ResultChatbot, ResultImage, ClassifierIndicator)
                      
from sqlalchemy import func, or_, and_, text, case, select, union
from ..helpers import percentage_calc
import pandas as pd
from itertools import combinations
from collections import defaultdict


def classifier_rows_of_study(model, study_id):
    """
    IDs of the ClassifierResult / ClassifierIndicator rows (``model``) that belong to a study:
    rows whose own study column is set, plus rows that only point to a result of the study
    (organic, AI answer, chatbot, AI source or image).

    One indexed lookup per path, combined with UNION. The previous single query joined all
    five result tables and filtered with ``OR`` across them, which PostgreSQL can only answer
    by reading the whole classifier table (of all studies).
    """
    paths = [
        (model.result_id, Result),
        (model.result_ai_id, ResultAi),
        (model.result_chatbot_id, ResultChatbot),
        (model.result_ai_source_id, ResultAiSource),
        (model.result_image_id, ResultImage),
    ]
    return union(
        select(model.id).where(model.study_id == study_id),
        *[select(model.id).join(target, column == target.id).where(target.study_id == study_id)
          for column, target in paths],
    )

DEVICE_LABELS = {'desktop': 'Desktop', 'mobile': 'Phone'}


def study_devices(study):
    """Devices of the searches the study's results come from (result, AI answer, AI source): {'desktop', 'mobile'}."""
    found = set()
    for model in (Result, ResultAi, ResultAiSource):
        found |= {d or 'desktop' for (d,) in db.session.query(model.device).filter(model.study_id == study.id).distinct()}
    return found


# short names of the result types for tabs with the device (two words fit on one line in a card)
SHORT_TYPES = {'Organic Results': 'Organic', 'SERP Results': 'SERPs'}


def device_group(label, device, split):
    """Group name of the dashboard: with the device when the study has results of both devices
    ("Organic · Phone"). Chatbot answers and images have no device and keep their name."""
    if not split or not device:
        return label
    return f"{SHORT_TYPES.get(label, label)} · {DEVICE_LABELS.get(device, device)}"


def get_result_stats(study):
    """
    Calculates scraping progress metrics and totals for all distinct source types.
    """
    from ..models import Serp 
    
    max_retries = 3
    total_results_to_process = db.session.query(Result.id).filter(Result.study_id == study.id).count()

    # same definition as the study page (app/utils/collection.py)
    from ..utils.collection import collection_progress
    if study.live_link_mode:
        collection_status_display = "not needed (Live Link mode)"
    else:
        collection_status_display = f"{collection_progress(study.id)['percent']}%"

    search_engines_count = db.session.query(Result.engine_text).filter(
        Result.study_id == study.id, 
        Result.engine_text.isnot(None)
    ).distinct().count()    

    result_stats = {
        "Search Queries": len(study.queries),
        "Search Engines": search_engines_count,
        "Pages Saved": collection_status_display
    }

    if total_results_to_process > 0:
        result_stats["Organic Results"] = total_results_to_process
        # results of desktop and phone searches (comparison studies): how many of each
        by_device = dict(db.session.query(Result.device, func.count(Result.id))
                         .filter(Result.study_id == study.id).group_by(Result.device).all())
        if len(by_device) > 1:
            result_stats["Organic Results (Desktop / Phone)"] = \
                f"{by_device.get('desktop', 0)} / {by_device.get('mobile', 0)}"

        if not study.live_link_mode:
            processed_results_count = db.session.query(Result.id)\
                .join(Result.source_associations)\
                .filter(Result.study_id == study.id, ResultSource.progress == 1)\
                .distinct().count()
            
            failed_results_count = db.session.query(Result.id)\
                .join(Result.source_associations)\
                .filter(Result.study_id == study.id, ResultSource.progress == -1, ResultSource.counter >= max_retries)\
                .distinct().count()
            
            retry_results_count = db.session.query(Result.id)\
                .join(Result.source_associations)\
                .filter(Result.study_id == study.id, ResultSource.progress == -1, ResultSource.counter < max_retries)\
                .distinct().count()
            
            if processed_results_count > 0 or failed_results_count > 0 or retry_results_count > 0:
                result_stats["Organic Results: Page Saved"] = processed_results_count
                result_stats["Organic Results: Page Not Saved"] = failed_results_count
                
                if retry_results_count > 0:
                    result_stats["Organic Results: Being Retried"] = retry_results_count

    serp_results_count = db.session.query(Serp.id).filter(Serp.study_id == study.id).count()
    if serp_results_count > 0:
        result_stats["Search Result Pages"] = serp_results_count

    ai_results_count = db.session.query(ResultAi.id).filter(ResultAi.study_id == study.id).count()
    if ai_results_count > 0:
        result_stats["AI Overviews"] = ai_results_count

    ai_sources_count = db.session.query(ResultAiSource.id).filter(ResultAiSource.study_id == study.id).count()
    if ai_sources_count > 0:
        result_stats["AI Sources"] = ai_sources_count
        
        if not study.live_link_mode:
            processed_ai_sources = db.session.query(ResultAiSource.id)\
                .filter(ResultAiSource.study_id == study.id, ResultAiSource.progress == 1).count()
            
            failed_ai_sources = db.session.query(ResultAiSource.id)\
                .filter(ResultAiSource.study_id == study.id, ResultAiSource.progress == -1, ResultAiSource.counter >= max_retries).count()
                
            retry_ai_sources = db.session.query(ResultAiSource.id)\
                .filter(ResultAiSource.study_id == study.id, ResultAiSource.progress == -1, ResultAiSource.counter < max_retries).count()

            if processed_ai_sources > 0 or failed_ai_sources > 0 or retry_ai_sources > 0:
                result_stats["AI Sources: Page Saved"] = processed_ai_sources
                result_stats["AI Sources: Page Not Saved"] = failed_ai_sources
                
                if retry_ai_sources > 0:
                    result_stats["AI Sources: Being Retried"] = retry_ai_sources

    image_results_count = db.session.query(ResultImage.id).filter(ResultImage.study_id == study.id).count()
    if image_results_count > 0:
        result_stats["Image Results"] = image_results_count
        if not study.live_link_mode:
            processed_img = db.session.query(ResultImage.id).filter(ResultImage.study_id == study.id, ResultImage.progress == 1).count()
            failed_img = db.session.query(ResultImage.id).filter(ResultImage.study_id == study.id, ResultImage.progress == -1, ResultImage.counter >= max_retries).count()
            if processed_img > 0 or failed_img > 0:
                result_stats["Image Results: Saved"] = processed_img
                result_stats["Image Results: Not Saved"] = failed_img

    chatbot_results_count = db.session.query(ResultChatbot.id).filter(ResultChatbot.study_id == study.id).count()
    if chatbot_results_count > 0:
        result_stats["Chatbot Answers"] = chatbot_results_count
        
    return result_stats

def get_evaluation_stats(study):
    """
    Computes performance summary markers for participant questionnaire progress.
    """
    num_questions = len(study.questions)
    if num_questions == 0:
        return {
            "Participants": len(study.participants),
            "Questions": 0,
            "Assessed": "0%",
            "Results Skipped": 0
        }

    evals = db.session.query(Answer).filter(Answer.study == study)
    
    if study.participants:
        evals = evals.filter(Answer.participant_id.isnot(None))
    
    evals_done_answers = evals.filter(Answer.status == 1).count()
    evals_skipped_answers = evals.filter(Answer.status == 2).count()
    evals_all_answers = evals.count()
    
    evals_finished_answers = evals_done_answers + evals_skipped_answers
    evals_stat = percentage_calc(evals_finished_answers, evals_all_answers, "str")

    skipped_items = evals_skipped_answers // num_questions if num_questions > 0 else 0

    evaluation_stats = {
        "Participants": len(study.participants),
        "Questions": num_questions,
        "Assessed": evals_stat,
        "Results Skipped": skipped_items
    }
    
    breakdown_query_obj = db.session.query(
        ResultType.display,
        func.count(Answer.id)
    ).select_from(Answer).join( 
        ResultType, Answer.resulttype == ResultType.id
    ).filter(
        Answer.study_id == study.id,
        Answer.status == 1
    )

    if study.participants:
        breakdown_query_obj = breakdown_query_obj.filter(Answer.participant_id.isnot(None))

    breakdown_query = breakdown_query_obj.group_by(
        ResultType.display
    ).order_by(
        ResultType.display
    ).all()
    
    if breakdown_query:
        breakdown_list = []
        for display_name, answer_count in breakdown_query:
            item_count = answer_count // num_questions
            breakdown_list.append({"type": display_name, "count": item_count})

        if breakdown_list:
            evaluation_stats['breakdown'] = breakdown_list

    return evaluation_stats


def get_classifier_stats(study, use_limit=True):
    """
    Groups classifier output trends, supporting standard classifiers and the multi-task LLM system.
    Dynamically unpacks JSON outputs so that metrics can be grouped by individual JSON keys.
    """
    if not study.classifier or study.live_link_mode:
        return None

    all_classifier_stats = {}
    import json
    import re
    from collections import defaultdict
    split = len(study_devices(study)) > 1
    # device of the search the classified item comes from (chatbots and images: none)
    device_col = func.coalesce(Result.device, ResultAiSource.device, ResultAi.device)

    def parse_llm_json(val):
        if not isinstance(val, str): return val
        v = val.strip()
        if v.startswith("```"):
            v = re.sub(r'^```[a-zA-Z]*\n?', '', v)
            v = re.sub(r'\n?```$', '', v).strip()
        try:
            return json.loads(v)
        except json.JSONDecodeError:
            m = re.search(r'\{.*\}', v, re.DOTALL)
            if m:
                try:
                    return json.loads(m.group(0))
                except:
                    pass
        raise ValueError("No JSON found")

    for classifier in study.classifier:
        
        source_type_case = case(
            (Result.id.isnot(None), 'Organic Results'),
            (ResultAiSource.id.isnot(None), 'AI Sources'),
            (ResultAi.id.isnot(None), 'AI Answers'),
            (ResultChatbot.id.isnot(None), 'Chatbots'),
            (ResultImage.id.isnot(None), 'Images'),
            else_='Unknown'
        )

        if classifier.name == 'universal_llm':
            target_id = func.coalesce(
                ClassifierIndicator.result_id, 
                ClassifierIndicator.result_ai_source_id, 
                ClassifierIndicator.result_ai_id, 
                ClassifierIndicator.result_chatbot_id,
                ClassifierIndicator.result_image_id
            )
            
            stats_query = db.session.query(
                source_type_case.label('source_type'),
                device_col.label('device'),
                ClassifierIndicator.indicator,
                ClassifierIndicator.value,
                func.count(target_id.distinct())
            ).select_from(ClassifierIndicator) \
             .outerjoin(Result, ClassifierIndicator.result_id == Result.id) \
             .outerjoin(ResultAiSource, ClassifierIndicator.result_ai_source_id == ResultAiSource.id) \
             .outerjoin(ResultAi, ClassifierIndicator.result_ai_id == ResultAi.id) \
             .outerjoin(ResultChatbot, ClassifierIndicator.result_chatbot_id == ResultChatbot.id) \
             .outerjoin(ResultImage, ClassifierIndicator.result_image_id == ResultImage.id) \
             .filter(
                ClassifierIndicator.classifier_id == classifier.id,
                ClassifierIndicator.id.in_(classifier_rows_of_study(ClassifierIndicator, study.id))
            ).group_by(source_type_case, device_col, ClassifierIndicator.indicator, ClassifierIndicator.value).all()

            if stats_query:
                for src_type, device, ind_name, val, count in stats_query:
                    src_type = device_group(src_type, device, split)
                    clean_name = ind_name.replace("LLM_", "")
                    task_key = f"LLM: {clean_name}"
                    
                    if task_key not in all_classifier_stats:
                        all_classifier_stats[task_key] = {'is_json': False, 'source_types': defaultdict(lambda: {'raw_stats': {}})}
                        
                    try:
                        parsed_val = parse_llm_json(val)
                        if isinstance(parsed_val, dict):
                            all_classifier_stats[task_key]['is_json'] = True
                            for k, v in parsed_val.items():
                                if 'keys' not in all_classifier_stats[task_key]['source_types'][src_type]:
                                    all_classifier_stats[task_key]['source_types'][src_type]['keys'] = defaultdict(lambda: defaultdict(int))
                                all_classifier_stats[task_key]['source_types'][src_type]['keys'][k][str(v)] += count
                        else:
                            raw_dict = all_classifier_stats[task_key]['source_types'][src_type]['raw_stats']
                            raw_dict[str(val)] = raw_dict.get(str(val), 0) + count
                    except ValueError:
                        raw_dict = all_classifier_stats[task_key]['source_types'][src_type]['raw_stats']
                        raw_dict[str(val)] = raw_dict.get(str(val), 0) + count

        else:
            target_id = func.coalesce(
                ClassifierResult.result_id, 
                ClassifierResult.result_ai_source_id, 
                ClassifierResult.result_ai_id, 
                ClassifierResult.result_chatbot_id,
                ClassifierResult.result_image_id
            )
            
            stats_query = db.session.query(
                source_type_case.label('source_type'),
                device_col.label('device'),
                ClassifierResult.value,
                func.count(target_id.distinct())
            ).select_from(ClassifierResult) \
             .outerjoin(Result, ClassifierResult.result_id == Result.id) \
             .outerjoin(ResultAiSource, ClassifierResult.result_ai_source_id == ResultAiSource.id) \
             .outerjoin(ResultAi, ClassifierResult.result_ai_id == ResultAi.id) \
             .outerjoin(ResultChatbot, ClassifierResult.result_chatbot_id == ResultChatbot.id) \
             .outerjoin(ResultImage, ClassifierResult.result_image_id == ResultImage.id) \
             .filter(
                ClassifierResult.classifier_id == classifier.id,
                ClassifierResult.id.in_(classifier_rows_of_study(ClassifierResult, study.id))
            ).group_by(source_type_case, device_col, ClassifierResult.value).all()

            if stats_query:
                task_key = classifier.display_name
                from ..utils.classifier_dashboard import loads as load_dashboard
                dashboard = load_dashboard(classifier.dashboard)
                if dashboard:
                    all_classifier_stats.setdefault(task_key, {
                        'is_json': False, 'source_types': defaultdict(lambda: {'raw_stats': {}})})
                    all_classifier_stats[task_key]['dashboard'] = dashboard
                    if dashboard.get('indicators'):
                        all_classifier_stats[task_key]['indicators'] = _indicator_stats(
                            study, classifier, [i['key'] for i in dashboard['indicators']], source_type_case,
                            device_col, split)
                for src_type, device, val, count in stats_query:
                    src_type = device_group(src_type, device, split)
                    if task_key not in all_classifier_stats:
                        all_classifier_stats[task_key] = {'is_json': False, 'source_types': defaultdict(lambda: {'raw_stats': {}})}
                        
                    try:
                        parsed_val = parse_llm_json(val)
                        if isinstance(parsed_val, dict):
                            all_classifier_stats[task_key]['is_json'] = True
                            for k, v in parsed_val.items():
                                if 'keys' not in all_classifier_stats[task_key]['source_types'][src_type]:
                                    all_classifier_stats[task_key]['source_types'][src_type]['keys'] = defaultdict(lambda: defaultdict(int))
                                all_classifier_stats[task_key]['source_types'][src_type]['keys'][k][str(v)] += count
                        else:
                            raw_dict = all_classifier_stats[task_key]['source_types'][src_type]['raw_stats']
                            raw_dict[str(val)] = raw_dict.get(str(val), 0) + count
                    except ValueError:
                        raw_dict = all_classifier_stats[task_key]['source_types'][src_type]['raw_stats']
                        raw_dict[str(val)] = raw_dict.get(str(val), 0) + count
                        
    def default_to_regular(d):
        if isinstance(d, defaultdict):
            d = {k: default_to_regular(v) for k, v in d.items()}
        return d
        
    return default_to_regular(all_classifier_stats) if all_classifier_stats else None

def _indicator_stats(study, classifier, keys, source_type_case, device_col, split):
    """
    Values of the indicators ``keys`` of a classifier in a study, as the dashboard block lists them:
    {source type: {indicator: {stored value: number of items}}}, grouped like get_classifier_stats().
    """
    target_id = func.coalesce(ClassifierIndicator.result_id, ClassifierIndicator.result_ai_source_id,
                              ClassifierIndicator.result_ai_id, ClassifierIndicator.result_chatbot_id,
                              ClassifierIndicator.result_image_id)
    rows = db.session.query(
        source_type_case.label('source_type'), device_col.label('device'),
        ClassifierIndicator.indicator, ClassifierIndicator.value, func.count(target_id.distinct())
    ).select_from(ClassifierIndicator) \
        .outerjoin(Result, ClassifierIndicator.result_id == Result.id) \
        .outerjoin(ResultAiSource, ClassifierIndicator.result_ai_source_id == ResultAiSource.id) \
        .outerjoin(ResultAi, ClassifierIndicator.result_ai_id == ResultAi.id) \
        .outerjoin(ResultChatbot, ClassifierIndicator.result_chatbot_id == ResultChatbot.id) \
        .outerjoin(ResultImage, ClassifierIndicator.result_image_id == ResultImage.id) \
        .filter(ClassifierIndicator.classifier_id == classifier.id,
                ClassifierIndicator.indicator.in_(keys),
                ClassifierIndicator.id.in_(classifier_rows_of_study(ClassifierIndicator, study.id))) \
        .group_by(source_type_case, device_col, ClassifierIndicator.indicator, ClassifierIndicator.value).all()
    out = {}
    for src_type, device, key, value, count in rows:
        group = out.setdefault(device_group(src_type, device, split), {}).setdefault(key, {})
        group[str(value)] = group.get(str(value), 0) + count
    return out


def get_top_main_domains(study, limit=10, device=None, split=None, only=None):
    """
    Compiles visibility matrices highlighting domain presence across standard search and AI channels.
    ``device``: only results of desktop or phone searches. Studies with results of both devices also get
    ``by_device`` ({'desktop': {...}, 'mobile': {...}}, the same lists per device) for the tabs of the dashboard.
    ``only``: (ids of organic results, ids of AI sources) to count, e.g. those with affiliate links
    (get_classifier_top_domains); each domain then also has ``domain_total``, all its results, and
    ``domain_share``, the share of them that are counted.
    """
    top_domains_data = {}
    r_dev = [Result.device == device] if device else []
    s_dev = [ResultAiSource.device == device] if device else []
    if only is not None:
        r_dev = r_dev + [Result.id.in_(sorted(only[0]))]
        s_dev = s_dev + [ResultAiSource.id.in_(sorted(only[1]))]

    total_q = db.session.query(Result.id).filter(
        Result.study_id == study.id, Result.main.isnot(None), *r_dev
    )
    total_count = total_q.count()

    if total_count > 0:
        query = db.session.query(
            Result.main,
            func.count(Result.id).label('count'),
            func.avg(Result.position).label('avg_pos')
        ).filter(
            Result.study_id == study.id,
            Result.main.isnot(None), *r_dev
        ).group_by(Result.main).order_by(func.count(Result.id).desc())

        if limit:
            query = query.limit(limit)

        results = query.all()
        top_domains_data['standard_results'] = [
            {
                "domain": domain,
                "count": count,
                "percentage": (count / total_count) * 100,
                "avg_position": avg_pos
            } for domain, count, avg_pos in results
        ]

    total_ai_sources_with_main = db.session.query(ResultAiSource.id).filter(
        ResultAiSource.study_id == study.id, ResultAiSource.main.isnot(None), *s_dev
    ).count()

    if total_ai_sources_with_main > 0:
        query = db.session.query(
            ResultAiSource.main,
            func.count(ResultAiSource.id).label('count'),
            func.avg(ResultAiSource.position).label('avg_pos')
        ).filter(
            ResultAiSource.study_id == study.id,
            ResultAiSource.main.isnot(None), *s_dev
        ).group_by(ResultAiSource.main).order_by(func.count(ResultAiSource.id).desc())
        
        if limit:
            query = query.limit(limit)

        top_ai_sources = query.all()

        top_domains_data['ai_sources'] = [
            {
                "domain": domain,
                "count": count,
                "percentage": (count / total_ai_sources_with_main) * 100,
                "avg_position": avg_pos
            } for domain, count, avg_pos in top_ai_sources
        ]

    if only is not None:
        for key, model in (('standard_results', Result), ('ai_sources', ResultAiSource)):
            items = top_domains_data.get(key) or []
            dev = [model.device == device] if device else []
            totals = dict(db.session.query(model.main, func.count(model.id)).filter(
                model.study_id == study.id, model.main.in_([i['domain'] for i in items]), *dev
            ).group_by(model.main).all()) if items else {}
            for item in items:
                item['domain_total'] = totals.get(item['domain'], item['count'])
                item['domain_share'] = item['count'] / item['domain_total'] * 100 if item['domain_total'] else 0

    if device is None and top_domains_data and (split if split is not None else len(study_devices(study)) > 1):
        top_domains_data['by_device'] = {d: get_top_main_domains(study, limit, device=d, only=only) or {}
                                         for d in ('desktop', 'mobile')}
    return top_domains_data if top_domains_data else None


def get_classifier_top_domains(study, limit=250):
    """
    Top domains of the results whose classifier value matches the "top_domains" condition of the classifier's
    dashboard block (app/utils/classifier_dashboard.py), e.g. pages with at least one affiliate link:
    [{'label', 'classifier', 'matched': {'organic': n, 'ai_sources': n}, 'data': get_top_main_domains(only=...)}].
    """
    from ..utils.classifier_dashboard import loads as load_dashboard, matches
    if study.live_link_mode:
        return []
    cards = []
    for classifier in study.classifier:
        view = (load_dashboard(classifier.dashboard) or {}).get('top_domains')
        if not view:
            continue
        rows = db.session.query(ClassifierResult.result_id, ClassifierResult.result_ai_source_id,
                                ClassifierResult.value).filter(
            ClassifierResult.classifier_id == classifier.id,
            ClassifierResult.id.in_(classifier_rows_of_study(ClassifierResult, study.id))).all()
        organic = {r for r, _, v in rows if r and matches(v, view['where'])}
        sources = {s for _, s, v in rows if s and matches(v, view['where'])}
        if not rows:
            continue
        cards.append({'label': view['label'], 'classifier': classifier.display_name,
                      'matched': {'organic': len(organic), 'ai_sources': len(sources)},
                      'data': get_top_main_domains(study, limit, only=(organic, sources)) or {}})
    return cards

def get_answer_stats(study):
    """
    Aggregates question options distribution details and descriptive numeric metrics.
    """
    if not study.questions:
        return None

    all_question_stats = []
    # questions of studies from old RAT versions may have no position: they come last, in the order they were made
    questions = sorted(study.questions, key=lambda q: (q.position is None, q.position or 0, q.id or 0))
    split = len(study_devices(study)) > 1                  # results of both devices: answers per device
    from ..models import Serp
    
    limit_val = int(study.result_count) if study.result_count else None

    for question in questions:
        stats = {
            "question_id": question.id,
            "title": question.title,
            "position": question.position,
            "type": question.questiontype.display,
            "by_type": {} 
        }
        
        q_base = db.session.query(
            Answer.value,
            ResultType.display,
            Result.position,
            Answer.result_id,
            Answer.result_ai_id,
            Answer.result_chatbot_id,
            text("answer.result_serp"),
            func.coalesce(Result.device, ResultAi.device, ResultAiSource.device, Serp.device)
        ).select_from(Answer)\
         .outerjoin(ResultType, Answer.resulttype == ResultType.id)\
         .outerjoin(Result, Answer.result_id == Result.id)\
         .outerjoin(ResultAi, Answer.result_ai_id == ResultAi.id)\
         .outerjoin(ResultAiSource, Answer.result_ai_source_id == ResultAiSource.id)\
         .outerjoin(Serp, Answer.result_serp_id == Serp.id)\
         .filter(
            Answer.study_id == study.id,
            Answer.question_id == question.id,
            Answer.status == 1,
            Answer.value.isnot(None)
         )

        if study.participants:
            q_base = q_base.filter(Answer.participant_id.isnot(None))
        # like agreement and assignment: answers of excluded participants do not count
        from app.models import Participant as _Participant
        q_base = q_base.filter(~Answer.participant_id.in_(
            db.session.query(_Participant.id).filter(_Participant.excluded.is_(True))))

        results = q_base.all()
        
        if not results: continue

        grouped_data = {} 

        for val, type_name, pos, r_id, ai_id, chat_id, serp_id, device in results:
            if limit_val and pos is not None and pos > limit_val:
                continue 
            
            if type_name:
                t_name = type_name
            elif serp_id:
                t_name = "SERP Results"
            elif chat_id:
                t_name = "Chatbots"
            elif ai_id:
                t_name = "AI Answers"
            else:
                t_name = "Organic Results"
                
            t_name = device_group(t_name, device, split)
            if t_name not in grouped_data:
                grouped_data[t_name] = []
            
            grouped_data[t_name].append(val)

        for type_label, values in grouped_data.items():
            type_stats = {}
            count = len(values)
            if count == 0: continue

            if question.questiontype.display in ('likert_scale', 'true_false', 'multiple_choice'):
                options_map = {opt.value: opt.label for opt in question.options}
                counts = {}
                
                if question.questiontype.display == 'multiple_choice':
                    for v in values:
                        if v:
                            for opt in v.split(','):
                                counts[opt] = counts.get(opt, 0) + 1
                else:
                    for v in values:
                        counts[v] = counts.get(v, 0) + 1
                
                type_stats['distribution'] = sorted([
                    {"value": v, "label": options_map.get(v, v), "count": c, "percentage": (c / count) * 100}
                    for v, c in counts.items()
                ], key=lambda x: x['count'], reverse=True)
                
                if question.questiontype.display == 'likert_scale':
                    are_numeric = all(opt.value.replace('.', '', 1).isdigit() for opt in question.options if opt.value)
                    if are_numeric:
                        nums = [float(v) for v in values if v and v.replace('.', '', 1).isdigit()]
                        if nums:
                            n = len(nums)
                            m = sum(nums) / n
                            var = sum([((x - m) ** 2) for x in nums]) / n
                            type_stats['numeric_stats'] = {"mean": m, "std_dev": var ** 0.5, "count": n}

            elif question.questiontype.display == 'scale_number':
                nums = [float(v) for v in values if v and v.replace('.', '', 1).isdigit()]
                if nums:
                    n = len(nums)
                    type_stats['numeric_stats'] = {
                        "count": n, "mean": sum(nums)/n, "min": min(nums), "max": max(nums)
                    }
                    type_stats['raw_values'] = nums
            
            else:
                text_answers = [str(v).strip() for v in values if v and str(v).strip()]
                if text_answers:
                    type_stats['comments'] = text_answers
            
            stats['by_type'][type_label] = type_stats

        if stats['by_type']:
            all_question_stats.append(stats)
            
    return all_question_stats if all_question_stats else None
    
def convert_answer_stats_to_df(answer_stats_data):
    """
    Flattens the structured question metrics dictionary format into a Pandas DataFrame.
    """
    if not answer_stats_data:
        return pd.DataFrame()

    rows = []
    for question in answer_stats_data:
        q_title = question['title']
        q_type = question['type']
        
        for type_name, type_data in question.get('by_type', {}).items():
            
            if q_type in ('likert_scale', 'true_false', 'multiple_choice'):
                for item in type_data.get('distribution', []):
                    rows.append({
                        'Question': q_title,
                        'Result Type': type_name,
                        'Type': q_type,
                        'Answer Label': item['label'],
                        'Answer Value': item.get('value', ''),
                        'Count': item['count'],
                        'Share (%)': f"{item['percentage']:.2f}"
                    })
            elif q_type == 'scale_number':
                stats = type_data.get('numeric_stats', {})
                for key, value in stats.items():
                    rows.append({
                        'Question': q_title,
                        'Result Type': type_name,
                        'Type': q_type,
                        'Answer Label': key.capitalize(),
                        'Answer Value': f"{value:.2f}" if isinstance(value, float) else value,
                        'Count': '',
                        'Share (%)': ''
                    })
    
    df = pd.DataFrame(rows)
    cols = ['Question', 'Result Type', 'Type', 'Answer Label', 'Answer Value', 'Count', 'Share (%)']
    cols = [c for c in cols if c in df.columns]
    df = df[cols] if not df.empty else df
    return df

def get_overlap_stats(study):
    """
    Calculates intersecting URL distributions across distinct search engines.
    Heavily optimized to fetch data in bulk rather than hammering the database
    with thousands of singular queries (fixes N+1 Query Timeout Problem).
    """
    engine_rows = db.session.query(Result.engine_text).filter(
        Result.study_id == study.id, 
        Result.engine_text.isnot(None)
    ).distinct().all()
    
    engines = [e[0] for e in engine_rows if e[0]]
    
    # Overlaps only make sense if there are at least two search engines
    if len(engines) <= 1:
        return None

    def get_nice_name(engine_str):
        parts = engine_str.split('_')
        if len(parts) >= 3:
            return f"{parts[0].capitalize()} ({parts[1].upper()} / {parts[2].upper()})"
        return engine_str.replace('_', ' ').title()

    # --- SUPER OPTIMIZATION: Fetch ALL relevant URLs in ONE single bulk query ---
    q = db.session.query(Result.query_id, Result.engine_text, Result.normalized_url).filter(
        Result.study_id == study.id,
        Result.normalized_url.isnot(None)
    )
    
    if study.result_count:
        q = q.filter(Result.position <= int(study.result_count))
        
    all_results = q.all()
    
    # Build memory map: data[query_id][engine_text] = set(urls)
    query_data = defaultdict(lambda: defaultdict(set))
    for q_id, engine, url in all_results:
        query_data[q_id][engine].add(url)

    overlap_list = []
    
    # Calculate intersections PER QUERY for every search engine pair purely in Python memory
    for e1, e2 in combinations(engines, 2):
        name1 = get_nice_name(e1)
        name2 = get_nice_name(e2)
        
        total_excl_1 = 0
        total_excl_2 = 0
        total_overlap = 0
        total_union = 0
        
        for qid, engine_dict in query_data.items():
            urls1 = engine_dict.get(e1, set())
            urls2 = engine_dict.get(e2, set())
            
            # If neither engine has data for this query, skip
            if not urls1 and not urls2:
                continue
                
            # Calculate Set Math rapidly in memory
            total_excl_1 += len(urls1 - urls2)
            total_excl_2 += len(urls2 - urls1)
            total_overlap += len(urls1.intersection(urls2))
            total_union += len(urls1.union(urls2))
            
        # Only append if there is actual data compared
        if total_union > 0:
            overlap_list.append({
                "SE_Pair": f"{name1}-{name2}", 
                "SE_1": name1, 
                "SE_1 exclusive": total_excl_1,
                "SE_2": name2, 
                "SE_2 exclusive": total_excl_2, 
                "Overlap": total_overlap, 
                "Total": total_union
            })
            
    return overlap_list if overlap_list else None
    

def get_query_evaluation_stats(study):
    """
    Assessment progress per query, from the same rules as the assignment (app/utils/assignment.py):
      items             assessable items of the query (current settings, all result types incl. AI sources, images)
      participants      participants who finished the query (all their items of it assessed or skipped)
      open              participants who are working on the query now
      progress_pct      share of the items assessed by at least one participant
    """
    from sqlalchemy import select
    from ..utils import assignment as asg

    queries = {q.id: {"text": q.query, "items": set(), "covered": set(), "finished": set(), "active": set()}
               for q in study.queries}
    if not queries:
        return None
    rules = asg.StudyRules(study)
    for t in asg.allowed_types(study) or asg.ITEM_TYPES:
        for item_id, query_id in db.session.execute(select(t.model.id, t.model.query_id)
                                                    .where(t.model.study_id == study.id, *rules.conditions(t))):
            if query_id in queries:
                queries[query_id]["items"].add((t.key, item_id))
    per_participant = {}
    for pid, items in asg.progress_rows(study).items():
        for key, v in items.items():
            q = queries.get(v['query'])
            if q is None:
                continue
            if v['done']:
                q["covered"].add(key)
            state = per_participant.setdefault((pid, v['query']), [True])
            state[0] = state[0] and v['done']
    for (pid, query_id), (all_done,) in per_participant.items():
        (queries[query_id]["finished"] if all_done else queries[query_id]["active"]).add(pid)

    result_list = []
    for q_id, data in queries.items():
        n_items = len(data["items"])
        covered = len(data["covered"] & data["items"])
        result_list.append({
            "id": q_id,
            "query_text": data["text"],
            "items": n_items,
            "participants_count": len(data["finished"]),
            "open_answers": len(data["active"]),
            "finished_answers": covered,
            "expected_answers": n_items,
            "progress_pct": round(100 * covered / n_items, 1) if n_items else 0,
        })

    result_list.sort(key=lambda x: x["progress_pct"])
    return result_list