"""
Unit tests for rat-backend/sources/libs/lib_db.py

Focus:
  - INSERT/UPDATE/SELECT: the SQL is sent, commit and close are called,
    return values are passed on
  - SQL parameters: user data goes into the parameter tuple, not into the SQL string
  - connection errors: connect_to_db raises them,
    check_db_connection catches them and returns False
"""
import importlib.util
import os
import sys
import unittest
from datetime import datetime, timedelta
from unittest.mock import MagicMock, call, patch

# ── load the module ───────────────────────────────────────────────────────────
_LIB_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    'rat-backend', 'sources', 'libs', 'lib_db.py',
)
_spec = importlib.util.spec_from_file_location('lib_db', _LIB_PATH)
_mod  = importlib.util.module_from_spec(_spec)
sys.modules['lib_db'] = _mod
_spec.loader.exec_module(_mod)

DB = _mod.DB

_CNF        = {'host': 'localhost', 'dbname': 'test', 'user': 'u', 'password': 'p'}
_JOB_SERVER = 'worker-1'
_REFRESH    = 48


# ── helper ────────────────────────────────────────────────────────────────────

def _mock_db(fetchone=None, fetchall=None):
    """Creates a DB instance and a fully mocked psycopg2 cursor."""
    cur = MagicMock()
    cur.fetchone.return_value  = fetchone
    cur.fetchall.return_value  = fetchall if fetchall is not None else []

    conn = MagicMock()
    conn.cursor.return_value = cur

    db = DB(_CNF, _JOB_SERVER, _REFRESH)
    return db, conn, cur


# ─────────────────────────────────────────────────────────────────────────────
# Connection
# ─────────────────────────────────────────────────────────────────────────────

class TestDBConnection(unittest.TestCase):

    def test_connect_to_db_passes_config_to_psycopg2(self):
        db = DB(_CNF, _JOB_SERVER, _REFRESH)
        with patch('lib_db.psycopg2.connect', return_value=MagicMock()) as mock_connect:
            db.connect_to_db()
            mock_connect.assert_called_once_with(**_CNF)

    def test_check_db_connection_returns_true_on_success(self):
        db, conn, _ = _mock_db()
        with patch('lib_db.psycopg2.connect', return_value=conn):
            self.assertTrue(db.check_db_connection())

    def test_check_db_connection_returns_false_on_error(self):
        import psycopg2
        db = DB(_CNF, _JOB_SERVER, _REFRESH)
        with patch('lib_db.psycopg2.connect',
                   side_effect=psycopg2.OperationalError('refused')):
            self.assertFalse(db.check_db_connection())

    def test_check_db_connection_closes_connection_on_success(self):
        db, conn, _ = _mock_db()
        with patch('lib_db.psycopg2.connect', return_value=conn):
            db.check_db_connection()
            conn.close.assert_called_once()


# ─────────────────────────────────────────────────────────────────────────────
# INSERT
# ─────────────────────────────────────────────────────────────────────────────

class TestInsertResultSource(unittest.TestCase):

    def setUp(self):
        self.db, self.conn, self.cur = _mock_db()
        self.patcher = patch('lib_db.psycopg2.connect', return_value=self.conn)
        self.patcher.start()

    def tearDown(self):
        self.patcher.stop()

    def test_execute_called_with_four_params(self):
        now = datetime.now()
        self.db.insert_result_source(42, 2, now, _JOB_SERVER)
        sql, params = self.cur.execute.call_args[0]
        self.assertEqual(len(params), 4)

    def test_params_contain_result_id(self):
        now = datetime.now()
        self.db.insert_result_source(99, 2, now, _JOB_SERVER)
        _, params = self.cur.execute.call_args[0]
        self.assertIn(99, params)

    def test_sql_uses_placeholders_not_values(self):
        self.db.insert_result_source(42, 2, datetime.now(), _JOB_SERVER)
        sql, _ = self.cur.execute.call_args[0]
        self.assertIn('%s', sql)
        self.assertNotIn('42', sql)

    def test_commit_called(self):
        self.db.insert_result_source(1, 2, datetime.now(), _JOB_SERVER)
        self.conn.commit.assert_called_once()

    def test_connection_closed(self):
        self.db.insert_result_source(1, 2, datetime.now(), _JOB_SERVER)
        self.conn.close.assert_called_once()


class TestInsertSource(unittest.TestCase):

    def setUp(self):
        self.db, self.conn, self.cur = _mock_db(fetchone=(7,))
        self.patcher = patch('lib_db.psycopg2.connect', return_value=self.conn)
        self.patcher.start()

    def tearDown(self):
        self.patcher.stop()

    def test_returns_new_id(self):
        result = self.db.insert_source('http://x.com', 2, datetime.now(),
                                       _JOB_SERVER, 'US')
        self.assertEqual(result, (7,))

    def test_sql_contains_returning(self):
        self.db.insert_source('http://x.com', 2, datetime.now(), _JOB_SERVER, 'US')
        sql, _ = self.cur.execute.call_args[0]
        self.assertIn('RETURNING', sql.upper())

    def test_url_in_params_not_in_sql(self):
        url = 'http://example.com/page'
        self.db.insert_source(url, 2, datetime.now(), _JOB_SERVER, 'US')
        sql, params = self.cur.execute.call_args[0]
        self.assertNotIn(url, sql)
        self.assertIn(url, params)

    def test_six_params_passed_with_the_device(self):
        self.db.insert_source('http://x.com', 2, datetime.now(), _JOB_SERVER, 'DE')
        _, params = self.cur.execute.call_args[0]
        self.assertEqual(len(params), 6)
        self.assertEqual(params[-1], 'desktop')
        self.db.insert_source('http://x.com', 2, datetime.now(), _JOB_SERVER, 'DE', 'mobile')
        self.assertEqual(self.cur.execute.call_args[0][1][-1], 'mobile')

    def test_commit_and_close_called(self):
        self.db.insert_source('http://x.com', 2, datetime.now(), _JOB_SERVER, 'US')
        self.conn.commit.assert_called_once()
        self.conn.close.assert_called_once()


# ─────────────────────────────────────────────────────────────────────────────
# UPDATE
# ─────────────────────────────────────────────────────────────────────────────

class TestUpdateSource(unittest.TestCase):

    def setUp(self):
        self.db, self.conn, self.cur = _mock_db()
        self.patcher = patch('lib_db.psycopg2.connect', return_value=self.conn)
        self.patcher.start()

    def tearDown(self):
        self.patcher.stop()

    def test_source_id_in_params(self):
        self.db.update_source(55, '/path/file', 1, 'text/html',
                              None, 200, datetime.now(), '{}')
        _, params = self.cur.execute.call_args[0]
        self.assertIn(55, params)

    def test_eight_params_passed(self):
        self.db.update_source(1, '/p', 1, 'text/html', None, 200, datetime.now(), '{}')
        _, params = self.cur.execute.call_args[0]
        self.assertEqual(len(params), 8)

    def test_commit_and_close_called(self):
        self.db.update_source(1, '/p', 1, 'text/html', None, 200, datetime.now(), '{}')
        self.conn.commit.assert_called_once()
        self.conn.close.assert_called_once()


class TestUpdateResult(unittest.TestCase):

    def setUp(self):
        self.db, self.conn, self.cur = _mock_db()
        self.patcher = patch('lib_db.psycopg2.connect', return_value=self.conn)
        self.patcher.start()

    def tearDown(self):
        self.patcher.stop()

    def test_four_params_in_correct_order(self):
        self.db.update_result(10, '1.2.3.4', 'example.com', 'http://example.com/final')
        _, params = self.cur.execute.call_args[0]
        # ip, main, final_url, result_id — result_id last (WHERE clause)
        self.assertEqual(params, ('1.2.3.4', 'example.com', 'http://example.com/final', 10))

    def test_main_domain_in_params_not_sql(self):
        domain = 'sensitive-domain.org'
        self.db.update_result(1, '0.0.0.0', domain, 'http://x.com')
        sql, params = self.cur.execute.call_args[0]
        self.assertNotIn(domain, sql)
        self.assertIn(domain, params)

    def test_commit_and_close_called(self):
        self.db.update_result(1, '0.0.0.0', 'x.com', 'http://x.com')
        self.conn.commit.assert_called_once()
        self.conn.close.assert_called_once()


class TestUpdateResultSource(unittest.TestCase):

    def setUp(self):
        self.db, self.conn, self.cur = _mock_db()
        self.patcher = patch('lib_db.psycopg2.connect', return_value=self.conn)
        self.patcher.start()

    def tearDown(self):
        self.patcher.stop()

    def test_six_params_passed(self):
        self.db.update_result_source(1, 2, 1, 3, datetime.now(), _JOB_SERVER)
        _, params = self.cur.execute.call_args[0]
        self.assertEqual(len(params), 6)

    def test_commit_and_close_called(self):
        self.db.update_result_source(1, 2, 1, 3, datetime.now(), _JOB_SERVER)
        self.conn.commit.assert_called_once()
        self.conn.close.assert_called_once()


class TestReplaceBin(unittest.TestCase):

    def test_bin_and_id_in_params(self):
        db, conn, cur = _mock_db()
        with patch('lib_db.psycopg2.connect', return_value=conn):
            db.replace_source_bin(5, b'\x89PNG')
            _, params = cur.execute.call_args[0]
            self.assertEqual(params, (b'\x89PNG', 5))


# ─────────────────────────────────────────────────────────────────────────────
# SELECT
# ─────────────────────────────────────────────────────────────────────────────

class TestSelectMethods(unittest.TestCase):

    def _run(self, method, *args, fetchone=None, fetchall=None):
        db, conn, cur = _mock_db(fetchone=fetchone, fetchall=fetchall)
        with patch('lib_db.psycopg2.connect', return_value=conn):
            result = getattr(db, method)(*args)
        return result, cur

    def test_get_sources_pending_returns_fetchall(self):
        rows = [{'id': 1, 'source': 2, 'result': 3}]
        result, _ = self._run('get_sources_pending', _JOB_SERVER, fetchall=rows)
        self.assertEqual(result, rows)

    def test_get_sources_pending_does_not_restrict_by_job_server(self):
        _, cur = self._run('get_sources_pending', _JOB_SERVER)
        args = cur.execute.call_args[0]
        sql = args[0]
        self.assertNotIn(_JOB_SERVER, sql)
        if len(args) > 1:
            self.assertNotIn(_JOB_SERVER, args[1])

    def test_get_source_check_by_result_id_returns_fetchone(self):
        result, _ = self._run('get_source_check_by_result_id', 42, fetchone=(10,))
        self.assertEqual(result, (10,))

    def test_get_source_check_by_result_id_passes_id_as_param(self):
        _, cur = self._run('get_source_check_by_result_id', 42)
        sql, params = cur.execute.call_args[0]
        self.assertNotIn('42', sql)
        self.assertIn(42, params)

    def test_get_result_source_returns_fetchone(self):
        result, _ = self._run('get_result_source', 7, fetchone=(3,))
        self.assertEqual(result, (3,))

    def test_get_result_source_returns_none_when_not_found(self):
        result, _ = self._run('get_result_source', 99, fetchone=None)
        self.assertIsNone(result)

    def test_get_result_content_returns_fetchone(self):
        row = ('192.168.1.1', 'example.com', 'http://example.com')
        result, _ = self._run('get_result_content', 5, fetchone=row)
        self.assertEqual(result, row)


# ─────────────────────────────────────────────────────────────────────────────
# get_source_check - time logic
# ─────────────────────────────────────────────────────────────────────────────

class TestGetSourceCheck(unittest.TestCase):

    def _run(self, created_at, fetchone_row):
        db, conn, _ = _mock_db(fetchone=fetchone_row)
        with patch('lib_db.psycopg2.connect', return_value=conn):
            return db.get_source_check('http://x.com', 'US')

    def test_fresh_source_returns_source_id(self):
        # created_at just now → diff < refresh_time (48h)
        result = self._run(datetime.now(), (42, datetime.now()))
        self.assertEqual(result, 42)

    def test_stale_source_returns_false(self):
        # created_at 100 hours ago → diff > 48h
        old = datetime.now() - timedelta(hours=100)
        result = self._run(old, (42, old))
        self.assertFalse(result)

    def test_no_source_returns_false(self):
        result = self._run(None, None)
        self.assertFalse(result)

    def _run_after_upload(self, saved, uploaded):
        db, conn, _ = _mock_db(fetchone=(42, saved))
        with patch('lib_db.psycopg2.connect', return_value=conn):
            return db.get_source_check('http://x.com', 'US', 'desktop', not_before=uploaded)

    def test_a_page_saved_after_the_upload_is_reused(self):
        """The same page in one upload (Google and Bing, several queries) is saved once."""
        uploaded = datetime.now() - timedelta(hours=2)
        self.assertEqual(self._run_after_upload(datetime.now() - timedelta(hours=1), uploaded), 42)

    def test_a_page_saved_before_the_upload_is_saved_again(self):
        """A study repeated the next day gets pages of its own day, not yesterday's (within the 48 hours)."""
        yesterday = datetime.now() - timedelta(hours=24)
        self.assertFalse(self._run_after_upload(yesterday, datetime.now() - timedelta(hours=1)))

    def test_without_an_upload_time_only_the_age_counts(self):
        self.assertEqual(self._run_after_upload(datetime.now() - timedelta(hours=24), None), 42)
        self.assertFalse(self._run_after_upload(datetime.now() - timedelta(hours=100), None))

    def test_url_and_country_passed_as_params(self):
        db, conn, cur = _mock_db(fetchone=None)
        with patch('lib_db.psycopg2.connect', return_value=conn):
            db.get_source_check('http://secret.com', 'DE')
        sql, params = cur.execute.call_args[0]
        self.assertNotIn('http://secret.com', sql)
        self.assertIn('http://secret.com', params)
        self.assertIn('DE', params)


class TestGetUploadTime(unittest.TestCase):
    """When a result was uploaded: organic results in result.created_at, AI sources in their AI answer."""

    def _run(self, composite_id, row=None):
        db, conn, cur = _mock_db(fetchone=row)
        with patch('lib_db.psycopg2.connect', return_value=conn):
            return db.get_upload_time(composite_id), cur

    def test_organic_result(self):
        when = datetime(2026, 12, 8, 10, 0)
        value, cur = self._run('result:7', (when,))
        sql, params = cur.execute.call_args[0]
        self.assertEqual(value, when)
        self.assertIn('FROM result WHERE id = %s', sql)
        self.assertEqual(params, (7,))

    def test_ai_source_uses_its_ai_answer(self):
        _, cur = self._run('result_ai_source:9', (datetime.now(),))
        sql, params = cur.execute.call_args[0]
        self.assertIn('JOIN result_ai ra ON ra.id = ras.result_ai', sql)
        self.assertEqual(params, (9,))

    def test_images_have_none(self):
        value, cur = self._run('result_image:3')
        self.assertIsNone(value)
        cur.execute.assert_not_called()


# ─────────────────────────────────────────────────────────────────────────────
# DELETE
# ─────────────────────────────────────────────────────────────────────────────

class TestDeleteMethods(unittest.TestCase):

    def setUp(self):
        self.db, self.conn, self.cur = _mock_db()
        self.patcher = patch('lib_db.psycopg2.connect', return_value=self.conn)
        self.patcher.start()

    def tearDown(self):
        self.patcher.stop()

    def test_delete_result_source_pending_passes_id_as_param(self):
        self.db.delete_result_source_pending(77)
        sql, params = self.cur.execute.call_args[0]
        self.assertIn('DELETE', sql.upper())
        self.assertNotIn('77', sql)
        self.assertIn(77, params)

    def test_delete_result_source_pending_commit_and_close(self):
        self.db.delete_result_source_pending(1)
        self.conn.commit.assert_called_once()
        self.conn.close.assert_called_once()

    def test_delete_source_pending_uses_update_not_delete(self):
        # "delete_source_pending" sets progress=0, does not physically DELETE
        self.db.delete_source_pending(5, 0, datetime.now())
        sql, _ = self.cur.execute.call_args[0]
        self.assertIn('UPDATE', sql.upper())

    def test_delete_source_pending_id_in_params_not_sql(self):
        self.db.delete_source_pending(123, 0, datetime.now())
        sql, params = self.cur.execute.call_args[0]
        self.assertNotIn('123', sql)
        self.assertIn(123, params)


# ─────────────────────────────────────────────────────────────────────────────
# Connection errors - propagation
# ─────────────────────────────────────────────────────────────────────────────

class TestConnectionErrors(unittest.TestCase):

    def _error(self):
        import psycopg2
        return psycopg2.OperationalError('connection refused')

    def test_insert_source_propagates_connection_error(self):
        import psycopg2
        db = DB(_CNF, _JOB_SERVER, _REFRESH)
        with patch('lib_db.psycopg2.connect', side_effect=self._error()):
            with self.assertRaises(psycopg2.OperationalError):
                db.insert_source('http://x.com', 2, datetime.now(), _JOB_SERVER, 'US')

    def test_update_result_propagates_connection_error(self):
        import psycopg2
        db = DB(_CNF, _JOB_SERVER, _REFRESH)
        with patch('lib_db.psycopg2.connect', side_effect=self._error()):
            with self.assertRaises(psycopg2.OperationalError):
                db.update_result(1, '0.0.0.0', 'x.com', 'http://x.com')

    def test_get_result_source_propagates_connection_error(self):
        import psycopg2
        db = DB(_CNF, _JOB_SERVER, _REFRESH)
        with patch('lib_db.psycopg2.connect', side_effect=self._error()):
            with self.assertRaises(psycopg2.OperationalError):
                db.get_result_source(1)

    def test_check_db_connection_catches_all_exceptions(self):
        db = DB(_CNF, _JOB_SERVER, _REFRESH)
        with patch('lib_db.psycopg2.connect', side_effect=Exception('unexpected')):
            self.assertFalse(db.check_db_connection())


# ─────────────────────────────────────────────────────────────────────────────
# SQL parameters - no injection risk
# ─────────────────────────────────────────────────────────────────────────────

class TestSQLParameterization(unittest.TestCase):
    """Makes sure that user data is always passed as %s parameters."""

    def _capture(self, method, *args, fetchone=None, fetchall=None):
        db, conn, cur = _mock_db(fetchone=fetchone, fetchall=fetchall)
        with patch('lib_db.psycopg2.connect', return_value=conn):
            getattr(db, method)(*args)
        return cur.execute.call_args[0]  # (sql, params)

    def test_insert_result_source_no_literal_values_in_sql(self):
        now = datetime.now()
        sql, params = self._capture('insert_result_source', 42, 2, now, 'server-x')
        self.assertNotIn('42', sql)
        self.assertNotIn('server-x', sql)
        self.assertIn('%s', sql)

    def test_insert_source_url_never_in_sql(self):
        url = "'; DROP TABLE source; --"
        sql, params = self._capture('insert_source', url, 2, datetime.now(), _JOB_SERVER, 'US')
        self.assertNotIn(url, sql)
        self.assertIn(url, params)

    def test_update_result_ip_never_in_sql(self):
        ip = '999.999.999.999'
        sql, params = self._capture('update_result', 1, ip, 'x.com', 'http://x.com')
        self.assertNotIn(ip, sql)
        self.assertIn(ip, params)

    def test_get_source_check_by_result_id_uses_tuple_param(self):
        sql, params = self._capture('get_source_check_by_result_id', 88)
        self.assertIsInstance(params, tuple)
        self.assertEqual(params, (88,))

    def test_replace_source_bin_binary_data_in_params_not_sql(self):
        data = b'\x00\x01\x02\x03'
        sql, params = self._capture('replace_source_bin', 3, data)
        self.assertIn(data, params)


if __name__ == '__main__':
    unittest.main()


class TestResetOwnClaims(unittest.TestCase):
    """DB.reset: items this server claimed go back to the queue; with before= (backend start) only the items
    claimed before that time, so the scrapers started just now keep theirs (local test 2026-11-27: after a restart
    two pages waited 15 minutes as "running")."""

    def setUp(self):
        self.db, self.conn, self.cur = _mock_db()
        self.cur.rowcount = 1
        self.patcher = patch('lib_db.psycopg2.connect', return_value=self.conn)
        self.patcher.start()

    def tearDown(self):
        self.patcher.stop()

    def _updates(self):
        return [(c[0][0], c[0][1]) for c in self.cur.execute.call_args_list]

    def test_stop_gives_back_all_own_items(self):
        released = self.db.reset(_JOB_SERVER)
        for sql, params in self._updates():
            self.assertIn('job_server = %s', sql)
            self.assertNotIn('created_at <', sql)
            self.assertEqual(params[1], _JOB_SERVER)
        self.assertEqual(released, 3)                          # one per table (rowcount 1 in this mock)
        self.conn.commit.assert_called_once()

    def test_start_gives_back_only_items_claimed_before(self):
        started = datetime(2026, 11, 27, 15, 4, 17)
        self.db.reset(_JOB_SERVER, before=started)
        updates = self._updates()
        self.assertEqual(len(updates), 6)                      # source + item table, three tables
        for sql, params in updates:
            self.assertIn('created_at < %s', sql)
            self.assertEqual(params[-1], started)
            self.assertEqual(params[1], _JOB_SERVER)


class TestResetScriptNames(unittest.TestCase):
    """sources_reset.py imports sys as _sys: a bare "sys" (local test 2026-11-27) made every first reset run after
    the start fail with NameError, so neither the pages of the old scrapers nor any stuck page were given back."""

    def test_no_bare_sys(self):
        import ast
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            'rat-backend', 'sources', 'sources_reset.py')
        tree = ast.parse(open(path, encoding='utf-8').read())
        bare = [n.lineno for n in ast.walk(tree) if isinstance(n, ast.Name) and n.id == 'sys']
        self.assertEqual(bare, [])
