"""
Classifier fixes (rat-backend/classifier):
- pages captured later (recaptured) are classified: 'source_failed' is reopened once the source exists
- failed LLM tasks are retried (up to max_counter attempts) instead of counting as done
- the hourly reset leaves running items alone; stopping a controller gives back its items
- claiming is serialized per classifier (no duplicate results)
- SEO / GEO score version 2: unreachable robots.txt is neutral, nofollow is found reliably,
  content and structured-data tool bonuses apply
"""
import ast
import importlib.util
import json
import os
import sys
import unittest
from unittest.mock import MagicMock, patch

from lxml import html

_BACKEND = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'rat-backend')
_CLF = os.path.join(_BACKEND, 'classifier')
if _BACKEND not in sys.path:
    sys.path.insert(0, _BACKEND)

_spec = importlib.util.spec_from_file_location('classifier_lib_db_fixes', os.path.join(_CLF, 'libs', 'lib_db.py'))
_lib_db = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_lib_db)
DB = _lib_db.DB


def _fake_conn(fetchone=None, fetchall=None):
    cur = MagicMock()
    cur.fetchone.return_value = fetchone
    cur.fetchall.return_value = fetchall or []
    conn = MagicMock()
    conn.cursor.return_value = cur
    conn.__enter__.return_value = conn
    conn.__exit__.return_value = False
    return conn, cur


def _sql(cur):
    return [c.args[0] for c in cur.execute.call_args_list]


class TestGetResults(unittest.TestCase):
    def _run(self, classifier_name):
        db = DB({}, 'srv', 48, 3)
        conn, cur = _fake_conn(fetchone={'name': classifier_name}, fetchall=[])
        with patch.object(db, 'connect_to_db', return_value=conn), \
             patch.object(db, 'get_study_llm_config', return_value=json.dumps([{'active': True, 'target_type': 'all'}])):
            db.get_results(5, 7)
        return _sql(cur), cur

    def test_rule_based_reopens_source_failed_and_claims_under_a_lock(self):
        sql, cur = self._run('seo_score')
        main = [s for s in sql if 'combined_results' in s][0]
        self.assertIn("cr.value = 'source_failed'", main)
        lock = [c for c in cur.execute.call_args_list if 'pg_advisory_xact_lock' in c.args[0]]
        self.assertEqual(lock[0].args[1], (_lib_db.CLAIM_LOCK_NAMESPACE, 5))
        self.assertLess(sql.index(lock[0].args[0]), sql.index(main))

    def test_llm_counts_failed_tasks_with_attempts_left_as_open(self):
        sql, _ = self._run('universal_llm')
        main = [s for s in sql if 'combined_results' in s][0]
        self.assertIn("ci.value IN ('error', 'error_api', 'error_timeout', 'error_invalid_json', 'error_empty')", main)
        self.assertIn('COALESCE(ci.retry_count, 0) < 3', main)


class TestLlmRetries(unittest.TestCase):
    def test_lock_retries_a_failed_task_only_while_attempts_are_left(self):
        db = DB({}, 'srv', 48, 3)
        conn, cur = _fake_conn(fetchone=(1,))
        with patch.object(db, 'connect_to_db', return_value=conn):
            self.assertTrue(db.lock_llm_indicator('LLM_Bias', 5, 'result:9', 'srv'))
        # the first statement is the claim lock (test_claiming_a_task_is_serialized_per_classifier)
        sql, params = next(c.args for c in cur.execute.call_args_list if 'UPDATE classifier_indicator' in c.args[0])
        self.assertIn('retry_count = COALESCE(retry_count, 0) + 1', sql)
        self.assertIn('COALESCE(retry_count, 0) < %s', sql)
        self.assertEqual(params[-1], 3)

    def test_claiming_a_task_is_serialized_per_classifier(self):
        """No unique index on classifier_indicator: without the lock two servers could both insert the task."""
        db = DB({}, 'srv', 48, 3)
        conn, cur = _fake_conn(fetchone=None)
        with patch.object(db, 'connect_to_db', return_value=conn):
            self.assertFalse(db.lock_llm_indicator('LLM_Bias', 5, 'result:9', 'srv'))
        first = cur.execute.call_args_list[0].args
        self.assertEqual(first, ('SELECT pg_advisory_xact_lock(%s, %s)', (_lib_db.LLM_TASK_LOCK_NAMESPACE, 5)))
        self.assertIn('WHERE NOT EXISTS', _sql(cur)[-1])           # the check and the insert come after it

    def test_sign_of_life_only_for_own_running_tasks(self):
        db = DB({}, 'srv', 48, 3)
        conn, cur = _fake_conn(fetchone=(1,))
        with patch.object(db, 'connect_to_db', return_value=conn):
            self.assertTrue(db.start_llm_indicator('LLM_Bias', 5, 'result_ai_source:9', 'srv'))
        sql, params = cur.execute.call_args_list[0].args
        self.assertIn('SET created_at = NOW()', sql)
        self.assertIn("value = 'in process' AND job_server = %s", sql)
        self.assertIn('result_ai_source = %s', sql)
        self.assertEqual(params, (5, 9, 'LLM_Bias', 'srv'))
        conn, cur = _fake_conn(fetchone=None)
        with patch.object(db, 'connect_to_db', return_value=conn):
            self.assertFalse(db.start_llm_indicator('LLM_Bias', 5, 'result:9', 'srv'))

    def test_plugin_skips_only_finished_tasks(self):
        source = open(os.path.join(_CLF, 'classifiers', 'universal_llm', 'universal_llm.py'), encoding='utf-8').read()
        self.assertIn("AND NOT (value IN ('error', 'error_api', 'error_timeout', 'error_invalid_json', 'error_empty')", source)


class TestLlmTwins(unittest.TestCase):
    """
    Results with the same saved page (e.g. found by two search engines) are often claimed in the same batch.
    The twin's answer may only be taken over when it is finished: copying its 'in process' left both results
    'in process' for good, without any LLM request.
    """

    def _plugin(self):
        sys.path.insert(0, os.path.join(_CLF, 'classifiers'))
        spec = importlib.util.spec_from_file_location(
            'universal_llm_twins', os.path.join(_CLF, 'classifiers', 'universal_llm', 'universal_llm.py'))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def _run(self, results, store, base_url='https://llm.example/v1', reset=(), answers=None, db_out=None):
        mod = self._plugin()
        db = MagicMock()
        # sign of life: False for tasks the reset gave back meanwhile
        db.start_llm_indicator.side_effect = lambda indicator, classifier_id, result_id, job_server: result_id not in reset
        db.max_counter = 3
        db._parse_id = DB({}, 'srv', 48, 3)._parse_id
        db.connect_to_db.return_value = _fake_conn()[0]
        db.get_study_llm_config.return_value = json.dumps([{
            'display_name': 'Stance', 'model': 'm', 'base_url': base_url, 'api_key': 'k',
            'prompt': 'Stance on {query}', 'target_type': 'all'}])

        def lock(indicator, classifier_id, result_id, job_server):
            store[(result_id, indicator)] = 'in process'
            return True

        def insert(indicator, value, classifier_id, result_id, job_server):
            store[(str(result_id), indicator)] = value

        db.lock_llm_indicator.side_effect = lock
        db.insert_indicator.side_effect = insert
        db.get_results_result_source.return_value = [{'result': 1}, {'result': 2}]
        db.get_indicators.side_effect = lambda composite: [
            {'indicator': ind, 'classifier': 5, 'value': v} for (rid, ind), v in store.items() if rid == composite]
        db.count_indicators.return_value = 1
        clf = mod.UniversalLlm(classifier_id=5, db=db, job_server='srv')
        clf.get_study_id = lambda result_id: 17
        clf.extract_clean_text = lambda result, helper: ('text of the page', None)
        clf._call_api = MagicMock(return_value=('{"stance": "PRO"}', 'stop'))
        if answers is not None:
            clf._call_api = MagicMock(side_effect=answers)
        if db_out is not None:
            db_out.append(db)
        local = MagicMock()                       # MLX model on macOS (libs/local_llm.py)
        local.return_value.chat.return_value = ('{"stance": "PRO"}', 'stop')
        with patch.object(mod, 'OpenAI', MagicMock()), patch.object(mod, 'LocalLlmBackend', local):
            clf.classify_results(results, MagicMock())
        return local.return_value.chat if base_url.startswith('mlx://') else clf._call_api

    def test_twins_in_one_batch_ask_once_and_none_stays_in_process(self):
        store = {}
        results = [{'id': 'result:1', 'source': 9, 'query': 'q'}, {'id': 'result:2', 'source': 9, 'query': 'q'},
                   {'id': 'result_ai_source:1', 'source': 9, 'query': 'q'}]
        api = self._run(results, store)
        self.assertEqual(api.call_count, 1)
        self.assertEqual(store, {('result:1', 'LLM_Stance'): '{"stance": "PRO"}',
                                 ('result:2', 'LLM_Stance'): '{"stance": "PRO"}',
                                 ('result_ai_source:1', 'LLM_Stance'): '{"stance": "PRO"}'})

    def test_the_same_with_a_local_model_on_macos(self):
        store = {}
        results = [{'id': 'result:1', 'source': 9, 'query': 'q'}, {'id': 'result:2', 'source': 9, 'query': 'q'}]
        chat = self._run(results, store, base_url='mlx://local')
        self.assertEqual(chat.call_count, 1)
        self.assertEqual(set(store.values()), {'{"stance": "PRO"}'})

    def test_a_task_reset_meanwhile_is_skipped(self):
        """A task reset after 30 minutes may be another server's now: no second LLM request, its value untouched."""
        store = {}
        results = [{'id': 'result:1', 'source': 9, 'query': 'q'}, {'id': 'result:3', 'source': 11, 'query': 'q'}]
        api = self._run(results, store, reset=('result:3',))
        self.assertEqual(api.call_count, 1)
        self.assertEqual(store[('result:1', 'LLM_Stance')], '{"stance": "PRO"}')
        self.assertEqual(store[('result:3', 'LLM_Stance')], 'in process')

    def test_an_answer_cut_off_at_the_limit_is_noted(self):
        # local test 2026-12-09: deepseek answers with a reason ran into 250 tokens; RAT asked again, which only
        # showed in the backend log. The limit the answer ran into is now noted for the study page.
        store, dbs = {}, []
        answers = [('{"reasoning": "The text is', 'length'), ('{"stance": "PRO"}', 'stop')]
        api = self._run([{'id': 'result:1', 'source': 9, 'query': 'q'}], store, answers=answers, db_out=dbs)
        self.assertEqual(api.call_count, 2)
        self.assertEqual(store[('result:1', 'LLM_Stance')], '{"stance": "PRO"}')
        dbs[0].set_indicator_cut_off.assert_called_once_with('LLM_Stance', 5, 'result:1', 500)   # default limit

    def test_an_answer_within_the_limit_clears_the_note(self):
        store, dbs = {}, []
        self._run([{'id': 'result:1', 'source': 9, 'query': 'q'}], store, db_out=dbs)
        dbs[0].set_indicator_cut_off.assert_called_once_with('LLM_Stance', 5, 'result:1', None)

    def test_only_finished_answers_are_taken_over(self):
        mod = self._plugin()
        finished = mod.UniversalLlm.is_finished_answer
        self.assertTrue(finished('{"stance": "PRO"}') and finished('source_failed'))
        self.assertFalse(finished('in process') or finished('error_api') or finished('error') or finished(''))


class TestCutOffNote(unittest.TestCase):
    def test_the_limit_is_stored_at_the_indicator(self):
        db = DB({}, 'srv', 48, 3)
        conn, cur = _fake_conn()
        with patch.object(db, 'connect_to_db', return_value=conn):
            db.set_indicator_cut_off('LLM_Stance', 5, 'result_ai_source:9', 250)
        sql, params = cur.execute.call_args.args
        self.assertIn('SET cut_off_at = %s', sql)
        self.assertIn('result_ai_source = %s', sql)
        self.assertEqual(params, (250, 5, 9, 'LLM_Stance'))

    def test_a_database_without_the_column_only_warns(self):
        db = DB({}, 'srv', 48, 3)
        conn, cur = _fake_conn()
        cur.execute.side_effect = Exception('column "cut_off_at" does not exist')
        with patch.object(db, 'connect_to_db', return_value=conn):
            db.set_indicator_cut_off('LLM_Stance', 5, 'result:9', 250)      # no exception


class TestReset(unittest.TestCase):
    def _reset(self, stopping):
        db = DB({}, 'srv', 48, 3)
        conn, cur = _fake_conn()
        with patch.object(db, 'connect_to_db', return_value=conn):
            db.reset('srv', stopping=stopping) if stopping else db.reset('srv')
        return cur

    def test_hourly_reset_only_touches_stale_items(self):
        cur = self._reset(False)
        for c in cur.execute.call_args_list[:3]:
            sql, params = c.args
            self.assertIn('(created_at < %s OR (%s AND job_server = %s) OR (job_server = %s AND created_at < %s))', sql)
            self.assertIn(False, params)
            self.assertIsNone(params[-1])                     # no start time: nothing of this server beyond 30 min

    def test_stop_gives_back_all_items_of_this_server(self):
        cur = self._reset(True)
        self.assertIn(True, cur.execute.call_args_list[0].args[1])

    def test_start_gives_back_what_this_server_took_before_the_start(self):
        # local test 2026-12-09: after a backend restart 16 geo_score items stayed 'in process' (99 %) for over
        # an hour: the classifier that took them was ended, the reset waited for 30 minutes plus the next hourly run
        from datetime import datetime
        started = datetime(2026, 12, 9, 16, 5, 48)
        db = DB({}, 'srv', 48, 3)
        conn, cur = _fake_conn()
        with patch.object(db, 'connect_to_db', return_value=conn):
            db.reset('local_test', before=started)
        for c in cur.execute.call_args_list[:3]:
            sql, params = c.args
            self.assertIn('OR (job_server = %s AND created_at < %s)', sql)
            self.assertEqual(params[-2:], ('local_test', started))
            self.assertIn(False, params)                      # not stopping: items taken after the start stay

    def test_reset_script_passes_the_start_time_on_the_first_run_only(self):
        job = open(os.path.join(_CLF, 'jobs', 'job_reset_classifier.py'), encoding='utf-8').read()
        self.assertIn("classifier_job += ' --startup ' + STARTED.isoformat(timespec='seconds')", job)
        self.assertIn('_first_run[0] = False', job)
        script = open(os.path.join(_CLF, 'classifier_reset.py'), encoding='utf-8').read()
        self.assertIn("datetime.fromisoformat(sys.argv[sys.argv.index('--startup') + 1])", script)
        self.assertIn('classifier_reset.reset(job_server, before=started)', script)


class TestScoreVersion(unittest.TestCase):
    def test_versions_and_runner(self):
        for name in ('seo_score', 'geo_score'):
            tree = ast.parse(open(os.path.join(_CLF, 'classifiers', name, f'{name}.py'), encoding='utf-8').read())
            consts = {n.targets[0].id: ast.literal_eval(n.value) for n in tree.body
                      if isinstance(n, ast.Assign) and getattr(n.targets[0], 'id', '') == 'SCORE_VERSION'}
            self.assertEqual(consts, {'SCORE_VERSION': '2'})
        runner = open(os.path.join(_CLF, 'classifier_runner.py'), encoding='utf-8').read()
        self.assertIn("db.score_version = str(getattr(module, 'SCORE_VERSION', '1'))", runner)

    def test_version_is_stored_with_the_result(self):
        db = DB({}, 'srv', 48, 3)
        db.score_version = '2'
        conn, cur = _fake_conn(fetchone=(1,))
        with patch.object(db, 'connect_to_db', return_value=conn):
            db.update_classification_result('probably_optimized', 'result:4', 5)
        sql, params = cur.execute.call_args_list[0].args
        self.assertIn('version=%s', sql)
        self.assertIn('2', params)


class TestSeoRules(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        seo_dir = os.path.join(_CLF, 'classifiers', 'seo_score')
        sys.path.insert(0, seo_dir)
        sys.modules.setdefault('seo_score_indicators', type(sys)('seo_score_indicators'))
        from seo_score import SeoScore
        cls.scorer = SeoScore()
        source = open(os.path.join(seo_dir, 'libs', 'indicators.py'), encoding='utf-8').read()
        node = next(n for n in ast.parse(source).body if getattr(n, 'name', '') == 'identify_nofollow')
        ns = {'html': html}
        exec(ast.get_source_segment(source, node), ns)
        cls.nofollow = staticmethod(ns['identify_nofollow'])

    def test_unreachable_robots_txt_is_neutral(self):
        score = self.scorer._calculate_technical_score
        self.assertEqual(score({'https': True, 'robots_txt': 1}), 40)
        self.assertEqual(score({'https': True, 'robots_txt': -1}), 20)    # version 1: 40
        self.assertEqual(score({'https': True, 'robots_txt': 0}), 0)

    def test_nofollow(self):
        page = """<html><head><meta name="Robots" content="noindex, NOFOLLOW"></head><body>
            <a rel="nofollow" href="a">a</a><a rel="nofollow noopener" href="b">b</a>
            <a rel="noopener" href="c">c</a><a rel="ugc NoFollow" href="d">d</a></body></html>"""
        self.assertEqual(self.nofollow(page), 4)                          # version 1: 1

    def test_content_and_micro_tools_are_set(self):
        seo_dir = os.path.join(_CLF, 'classifiers', 'seo_score')
        source = open(os.path.join(seo_dir, 'seo_score.py'), encoding='utf-8').read()
        self.assertIn("'tools_content': plugins.get('tools content', [])", source)
        self.assertIn("'tools_micro': plugins.get('tools micro', [])", source)
        config = json.load(open(os.path.join(seo_dir, 'config', 'evaluation.ini'), encoding='utf-8'))
        self.assertEqual(config['text-match']['tools micro'], {'source': '/lists/micro.csv'})
        self.assertTrue(os.path.isfile(os.path.join(seo_dir, 'lists', 'micro.csv')))

    def test_geo_nofollow_is_fixed_too(self):
        for name in ('geo_indicators.py', 'indicators.py'):
            source = open(os.path.join(_CLF, 'classifiers', 'geo_score', 'libs', name), encoding='utf-8').read()
            self.assertIn('//meta[translate(@name', source)
            self.assertNotIn("xpath_robot = '/meta", source)



class TestClassifierTemplate(unittest.TestCase):
    """The template follows the interface the runner uses (class with get_indicators / process_result)."""

    def test_template_runs_through_the_base_class(self):
        sys.path.insert(0, os.path.join(_CLF, 'classifiers'))
        spec = importlib.util.spec_from_file_location(
            'classifier_template_mod', os.path.join(_CLF, 'classifiers', 'classifier_template', 'classifier_template.py'))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.assertTrue(hasattr(mod, 'ClassifierTemplate'))          # Helper.to_camel_case('classifier_template')
        db = MagicMock()
        clf = mod.ClassifierTemplate(classifier_id=5, db=db, job_server='srv')
        helper = MagicMock()
        helper.decode_code.return_value = '<html><body>' + 'rat ' * 8 + '</body></html>'
        result = {'id': 'result:1', 'fk_column': 'result', 'url': 'https://e.org/rat', 'main': 'https://e.org',
                  'query': 'rat', 'status_code': 200, 'error_code': None, 'file_path': 'x.zip'}
        clf.classify_results([result], helper)
        db.update_classification_result.assert_called_once_with('about the query', 'result:1', 5)
        stored = {c.args[0]: c.args[1] for c in db.insert_indicator.call_args_list}
        self.assertEqual(stored['query_mentions'], '8')

    def test_dangerous_duplicate_delete_is_gone(self):
        self.assertFalse(hasattr(DB, 'deleteClassifierDuplicates'))



class TestNulCharacters(unittest.TestCase):
    """PostgreSQL rejects NUL (0x00) in text; page text sometimes contains it."""

    def _params(self, call_db):
        db = DB({}, 'srv', 48, 3)
        conn, cur = _fake_conn(fetchone=None)
        with patch.object(db, 'connect_to_db', return_value=conn):
            call_db(db)
        return [p for c in cur.execute.call_args_list if len(c.args) > 1 for p in c.args[1]]

    def test_indicator_value_is_stored_without_nul(self):
        params = self._params(lambda db: db.insert_indicator('title', 'Hello\x00 World', 5, 'result:9', 'srv'))
        self.assertIn('Hello World', params)
        self.assertFalse(any(isinstance(p, str) and '\x00' in p for p in params))

    def test_classification_result_is_stored_without_nul(self):
        params = self._params(lambda db: db.insert_classification_result(5, 'a\x00b', 'result:9', 'srv'))
        self.assertIn('ab', params)

    def test_numbers_are_left_alone(self):
        params = self._params(lambda db: db.insert_indicator('words', 42, 5, 'result:9', 'srv'))
        self.assertIn(42, params)

if __name__ == '__main__':
    unittest.main()
