"""
Excel report export (rat-frontend/app/views/export.py): helpers against the real code,
the written workbook, and the export route with a sheet selection.
"""
import io
import re
import zipfile

import pandas as pd
import pytest
from app import db

from app.views.export import (SHEETS, classifier_rows_sql, classifier_stats_to_df, classifier_value_columns,
                              fill_serp_queries, indicator_value_columns, expected_llm_keys,
                              new_workbook, write_sheet)


class TestClassifierStatsSheet:
    """get_classifier_stats() structure: {classifier: {'is_json', 'source_types': {type: {'raw_stats', 'keys'}}}}."""

    def test_raw_values_with_share_per_source_type(self):
        stats = {'SEO Score': {'is_json': False, 'source_types': {
            'Organic Results': {'raw_stats': {'80': 3, '20': 1}},
            'Images': {'raw_stats': {'50': 2}},
        }}}
        df = classifier_stats_to_df(stats)
        assert list(df.columns) == ['Classifier', 'Source Type', 'Key', 'Value', 'Count', 'Percentage']
        row = df[(df['Source Type'] == 'Organic Results') & (df['Value'] == '80')].iloc[0]
        assert (row['Count'], row['Percentage'], row['Key']) == (3, '75.00%', '')
        assert df[df['Source Type'] == 'Images']['Percentage'].tolist() == ['100.00%']

    def test_json_keys_get_their_own_rows(self):
        stats = {'LLM: Bias': {'is_json': True, 'source_types': {
            'AI Sources': {'raw_stats': {'error_api': 1}, 'keys': {'bias': {'yes': 1, 'no': 3}}},
        }}}
        df = classifier_stats_to_df(stats)
        bias = df[df['Key'] == 'bias'].set_index('Value')
        assert bias.loc['no', 'Count'] == 3 and bias.loc['no', 'Percentage'] == '75.00%'
        assert df[df['Key'] == '']['Value'].tolist() == ['error_api']

    def test_no_stats(self):
        assert classifier_stats_to_df(None).empty
        assert classifier_stats_to_df({}).empty


class TestValueColumns:
    def test_classifier_value_json_and_plain(self):
        assert classifier_value_columns('{"geo": 3}') == {'geo': 3}
        assert classifier_value_columns('```json\n{"a": 1}\n```') == {'a': 1}
        assert classifier_value_columns('42') == {'Raw_Value': '42'}
        assert classifier_value_columns(None) == {'Raw_Value': None}

    def test_indicator_keeps_only_prompt_keys(self):
        expected = expected_llm_keys('[{"display_name": "Bias", "active": true, "prompt": "JSON {\\"bias\\": \\"yes|no\\"}"}]')
        assert expected == {'Bias': ['bias']}
        assert indicator_value_columns('{"bias": "no", "extra": 1}', 'LLM_Bias', expected) == {'bias': 'no'}
        assert indicator_value_columns('text {"bias": "yes"} text', 'LLM_Bias', expected) == {'bias': 'yes'}
        assert indicator_value_columns('error_api', 'LLM_Bias', expected) == {'Raw_Value': 'error_api'}
        assert indicator_value_columns('7', 'ind1', expected) == {'Raw_Value': '7'}


class TestSerpQueries:
    def test_serp_answers_get_query_from_results_else_first_query(self):
        df = pd.DataFrame({
            'Query ID': [5, None, None], 'Keyword (Query)': ['kaffee', None, None],
            'Source Type': ['Search Result', 'SERP Result', 'SERP Result'], 'Source ID': [1, 10, 11],
        })
        out = fill_serp_queries(df, {10: 7}, {5: 'kaffee', 7: 'tee'})
        assert out['Query ID'].tolist() == [5, 7, 5]
        assert out['Keyword (Query)'].tolist() == ['kaffee', 'tee', 'kaffee']


def test_classifier_rows_sql_has_one_indexed_branch_per_path():
    sql = classifier_rows_sql('classifier_indicator')
    assert sql.count('UNION') == 5
    assert ' OR ' not in sql


def _sheet_xml(data, n=1):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return z.read(f'xl/worksheets/sheet{n}.xml').decode()


def _sheet_names(data):
    """Sheet names from the workbook XML (no Excel reader needed)."""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return re.findall(r'<sheet name="([^"]+)"', z.read('xl/workbook.xml').decode())


class TestWorkbook:
    def test_texts_stay_text_and_dates_are_dates(self):
        out = io.BytesIO()
        wb = new_workbook(out)
        df = pd.DataFrame({'Title': ['=HYPERLINK("http://evil")', 'ok'],
                           'URL': ['https://example.org/a', None],
                           'Timestamp': [pd.Timestamp('2026-11-15 10:00:00'), pd.NaT],
                           'Score': [1.5, float('nan')]})
        write_sheet(wb, 'Data', df, wb.add_format({'bold': True}))
        wb.close()
        xml = _sheet_xml(out.getvalue())
        assert '<f>' not in xml                    # no formula
        assert '<hyperlink' not in xml             # URLs are plain text (no 65,530 limit)
        pytest.importorskip('openpyxl')
        back = pd.read_excel(io.BytesIO(out.getvalue()))
        assert back['Title'][0] == '=HYPERLINK("http://evil")'
        assert back['URL'][0] == 'https://example.org/a'
        assert back['Timestamp'][0] == pd.Timestamp('2026-11-15 10:00:00')
        assert pd.isna(back['Score'][1]) and pd.isna(back['URL'][1])


class TestExportRoute:
    def test_page_lists_sheets_as_checkboxes(self, auth_client, study_id):
        r = auth_client.get(f'/{study_id}/export')
        assert r.status_code == 200
        assert b'name="sheets"' in r.data

    def test_export_contains_only_selected_sheets(self, app, auth_client, study_id, tmp_path):
        from app.models import ExportJob
        import export_worker
        app.config['EXPORT_FOLDER'] = str(tmp_path)
        auth_client.post(f'/{study_id}/export', data={'sheets': ['study_metadata', 'result_stats']})
        export_worker.work(once=True)
        with app.app_context():
            job = ExportJob.query.filter_by(study_id=study_id).one()
            with zipfile.ZipFile(tmp_path / job.file_name) as z:
                xlsx = z.read(next(n for n in z.namelist() if n.endswith('.xlsx')))
            db.session.delete(job)
            db.session.commit()
        assert _sheet_names(xlsx) == ['Study Overview', 'Result Stats']

    def test_without_selection_every_sheet_is_requested(self, app, auth_client, study_id):
        from app.models import ExportJob
        import json
        auth_client.post(f'/{study_id}/export', data={})
        with app.app_context():
            job = ExportJob.query.filter_by(study_id=study_id).one()
            sheets = json.loads(job.sheets)
            db.session.delete(job)
            db.session.commit()
        assert sheets == [key for key, _ in SHEETS]
