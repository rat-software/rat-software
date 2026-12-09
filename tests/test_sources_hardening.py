"""
Scraper robustness (rat-backend/sources):
- jobs are claimed atomically (advisory lock + conditional updates) and checked before scraping
- only the scraper's own browser processes are killed, never every Chrome on the server
- timeouts do not wait for a hanging worker
- proxy credentials never reach error codes or logs
The same behaviour was checked against PostgreSQL with concurrent scrapers.
"""
import ast
import importlib.util
import os
import sys
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from unittest.mock import MagicMock, patch

_BACKEND = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'rat-backend')
_SOURCES = os.path.join(_BACKEND, 'sources')
if _BACKEND not in sys.path:
    sys.path.insert(0, _BACKEND)

from rat_net import mask_credentials  # noqa: E402

_spec = importlib.util.spec_from_file_location('lib_db_hardening', os.path.join(_SOURCES, 'libs', 'lib_db.py'))
_lib_db = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_lib_db)
DB = _lib_db.DB


def _definitions(path, names, namespace):
    """Execute only the named top-level functions/classes/assignments of a source file."""
    source = open(path, encoding='utf-8').read()
    tree = ast.parse(source)
    wanted = []
    for node in tree.body:
        name = getattr(node, 'name', None)
        if isinstance(node, ast.Assign):
            name = getattr(node.targets[0], 'id', None)
        if name in names:
            wanted.append(ast.get_source_segment(source, node))
    exec('\n\n'.join(wanted), namespace)
    return namespace


class TestMaskCredentials(unittest.TestCase):
    def test_hides_user_and_password(self):
        self.assertEqual(mask_credentials('http://alice:s3cr3t@10.0.0.1:3128'), 'http://***:***@10.0.0.1:3128')
        self.assertEqual(mask_credentials('alice:s3cr3t@proxy.example:80'), '***:***@proxy.example:80')
        self.assertIn('http://***:***@host:3128/', mask_credentials(
            "ProxyError('Unable to connect to proxy http://u:p@host:3128/')"))

    def test_leaves_other_text_alone(self):
        for text in ('https://example.org/a:b', 'timeout after 12:30', 'no proxy', ''):
            self.assertEqual(mask_credentials(text), text)
        self.assertIsNone(mask_credentials(None))

    def test_update_source_stores_masked_error(self):
        db = DB({}, 'w', 48)
        conn, cur = MagicMock(), MagicMock()
        conn.cursor.return_value = cur
        with patch.object(db, 'connect_to_db', return_value=conn):
            db.update_source(1, None, -1, 'error', 'proxy http://a:b@h:1 failed', -1, datetime.now(), '')
        self.assertNotIn('a:b@', str(cur.execute.call_args))


class TestClaim(unittest.TestCase):
    def _db(self, fetchone_results, rows):
        db = DB({}, 'w', 48)
        cur = MagicMock()
        cur.fetchall.return_value = rows
        cur.fetchone.side_effect = fetchone_results
        conn = MagicMock()
        conn.cursor.return_value = cur
        return db, conn, cur

    def test_claims_under_an_advisory_lock_and_only_open_items(self):
        rows = [('result:1', 'https://a', 'Germany', 'de'), ('result_ai_source:2', 'https://b', None, None)]
        db, conn, cur = self._db([(10,), None], rows)        # result:1 claimed, ai source already taken
        with patch.object(db, 'connect_to_db', return_value=conn):
            claimed = db.get_sources('w')
        sql = [c.args[0] for c in cur.execute.call_args_list]
        self.assertIn('pg_advisory_xact_lock', sql[0])
        self.assertEqual([c[0] for c in claimed], ['result:1'])
        self.assertTrue(any('progress = 0 AND counter < 3' in s for s in sql))
        self.assertTrue(any('progress IS NULL OR (progress = 0' in s for s in sql))
        conn.commit.assert_called_once()
        self.assertIsNotNone(db.claimed_at)

    def test_new_organic_item_is_inserted_only_if_nobody_else_did(self):
        db, conn, cur = self._db([None, (11,)], [('result:3', 'https://c', None, None)])
        with patch.object(db, 'connect_to_db', return_value=conn):
            self.assertEqual(len(db.get_sources('w')), 1)
        insert = [c.args[0] for c in cur.execute.call_args_list if 'INSERT' in c.args[0]][0]
        self.assertIn('WHERE NOT EXISTS', insert)

    def test_failed_claim_is_rolled_back(self):
        db, conn, cur = self._db([], [])
        cur.execute.side_effect = [None, RuntimeError('db down')]
        with patch.object(db, 'connect_to_db', return_value=conn):
            with self.assertRaises(RuntimeError):
                db.get_sources('w')
        conn.rollback.assert_called_once()
        conn.close.assert_called_once()

    def test_start_item_checks_the_claim_time(self):
        db = DB({}, 'w', 48)
        cur, conn = MagicMock(), MagicMock()
        conn.cursor.return_value = cur
        claimed = datetime(2026, 11, 15, 12, 0, 0, 123456)
        for row, expected in (((1,), True), (None, False)):
            cur.fetchone.return_value = row
            with patch.object(db, 'connect_to_db', return_value=conn):
                self.assertIs(db.start_item('result_image:5', claimed), expected)
        sql, params = cur.execute.call_args.args
        self.assertIn('progress = 2 AND created_at = %s', sql)
        self.assertEqual(params[1:], (5, claimed))

    def test_stuck_items_wait_fifteen_minutes(self):
        self.assertEqual(_lib_db.STUCK_AFTER_MINUTES, 15)


class TestTimeouts(unittest.TestCase):
    def setUp(self):
        self.ns = _definitions(os.path.join(_SOURCES, 'sources_scraper.py'), {'run_with_timeout', 'error_result'},
                               {'threading': threading, 'mask_credentials': mask_credentials})

    def test_hanging_call_does_not_block_the_caller(self):
        start = time.monotonic()
        with self.assertRaises(TimeoutError):
            self.ns['run_with_timeout'](time.sleep, 0.2, 5)
        self.assertLess(time.monotonic() - start, 1.5)

    def test_result_and_errors_are_passed_on(self):
        self.assertEqual(self.ns['run_with_timeout'](lambda x: x * 2, 1, 21), 42)
        with self.assertRaises(ValueError):
            self.ns['run_with_timeout'](int, 1, 'x')

    def test_error_result_is_masked(self):
        r = self.ns['error_result']('https://e.org', 'proxy http://u:p@h:1 failed')
        self.assertEqual(r['error_codes'], 'proxy http://***:***@h:1 failed')
        self.assertEqual(r['request']['content_type'], 'error')

    def test_executor_exit_does_not_wait_for_a_hanging_worker(self):
        ns = _definitions(os.path.join(_SOURCES, 'libs', 'lib_sources.py'), {'NonBlockingExecutor'},
                          {'ThreadPoolExecutor': ThreadPoolExecutor})
        release = threading.Event()
        start = time.monotonic()
        with ns['NonBlockingExecutor'](max_workers=1) as ex:
            future = ex.submit(release.wait, 10)
            with self.assertRaises(Exception):
                future.result(timeout=0.2)
        self.assertLess(time.monotonic() - start, 1.5)
        release.set()


class TestBrowserCleanup(unittest.TestCase):
    def _proc(self, pid, name):
        p = MagicMock()
        p.pid = pid
        p.name.return_value = name
        return p

    def test_kills_only_own_browser_processes(self):
        psutil = MagicMock()
        psutil.Error = Exception
        own = [self._proc(1, 'chrome'), self._proc(2, 'chromedriver'), self._proc(3, 'python')]
        psutil.Process.return_value.children.return_value = own
        ns = _definitions(os.path.join(_SOURCES, 'libs', 'lib_sources.py'),
                          {'BROWSER_PROCESS_NAMES', 'kill_own_browser_processes'},
                          {'psutil': psutil, 'rat_log': MagicMock()})
        self.assertEqual(ns['kill_own_browser_processes'](), 2)
        own[0].kill.assert_called_once()
        own[1].kill.assert_called_once()
        own[2].kill.assert_not_called()
        psutil.process_iter.assert_not_called()          # never looks at other processes

    def test_no_global_kill_commands_left(self):
        source = open(os.path.join(_SOURCES, 'libs', 'lib_sources.py'), encoding='utf-8').read()
        for pattern in ('run("pkill', "system(\"pkill", 'ps aux'):
            self.assertNotIn(pattern, source)



class TestWatchdogQuietForEndedProcesses(unittest.TestCase):
    """Chrome helpers that already ended with their parent are not logged as errors."""

    def test_no_such_process_is_caught_before_the_error_log(self):
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            'rat-backend', 'sources', 'libs', 'lib_sources.py')
        src = open(path, encoding='utf-8').read()
        error_log = src.index('Error killing process')
        quiet = src.rfind('except psutil.NoSuchProcess', 0, error_log)
        self.assertNotEqual(quiet, -1)
        self.assertLess(error_log - quiet, 300)

if __name__ == '__main__':
    unittest.main()
