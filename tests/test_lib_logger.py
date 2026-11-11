"""
Unit tests for the central backend log.

rat-backend/rat_logging.py
    get_logger(component) writes every record as one line
    "YYYY-MM-DD HH:MM:SS | LEVEL | component | server | pid N | message"
    to <log_dir>/rat-backend_YYYY-MM-DD.log and masks credentials.

rat-backend/sources/libs/lib_logger.py
    Logger().write_to_log(msg) is kept for compatibility and writes to the
    same central log.
"""

import importlib.util
import logging
import os
import re
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

_BACKEND = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'rat-backend')
sys.path.insert(0, _BACKEND)

import rat_logging  # noqa: E402

_LIB_PATH = os.path.join(_BACKEND, 'sources', 'libs', 'lib_logger.py')
_spec = importlib.util.spec_from_file_location('lib_logger_central', _LIB_PATH)
lib_logger = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lib_logger)

LINE = re.compile(
    r'^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} \| (?P<level>[A-Z]+)\s* \| (?P<component>\S+)\s* \| '
    r'(?P<server>\S+) \| pid \d+ \| (?P<msg>.*)$'
)


class _LogDirTestCase(unittest.TestCase):
    """Points the central log at a temp dir and resets it after each test."""

    env = {}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        env = {'RAT_LOG_DIR': self.tmp.name, 'RAT_SERVER_NAME': 'test-server',
               'RAT_LOG_LEVEL': 'DEBUG', 'RAT_LOG_CONSOLE_LEVEL': 'CRITICAL', **self.env}
        self.patcher = patch.dict(os.environ, env)
        self.patcher.start()
        self.hook = sys.excepthook
        rat_logging.setup_logging(force=True)

    def tearDown(self):
        for h in list(logging.getLogger('rat').handlers):
            h.close()
        self.patcher.stop()
        sys.excepthook = self.hook
        rat_logging.setup_logging(force=True)
        self.tmp.cleanup()

    def lines(self):
        files = [f for f in os.listdir(self.tmp.name) if f.endswith('.log')]
        self.assertEqual(len(files), 1, files)
        self.assertRegex(files[0], r'^rat-backend_\d{4}-\d{2}-\d{2}\.log$')
        with open(os.path.join(self.tmp.name, files[0]), encoding='utf-8') as f:
            return f.read().splitlines()


class TestFormat(_LogDirTestCase):

    def test_line_has_all_fields(self):
        rat_logging.get_logger('sources').warning('Timeout after %s s', 300)
        m = LINE.match(self.lines()[-1])
        self.assertIsNotNone(m)
        self.assertEqual(m['level'], 'WARNING')
        self.assertEqual(m['component'], 'sources')
        self.assertEqual(m['server'], 'test-server')
        self.assertEqual(m['msg'], 'Timeout after 300 s')

    def test_components_share_one_file(self):
        rat_logging.get_logger('sources').info('a')
        rat_logging.get_logger('classifier.seo_score').info('b')
        rat_logging.get_logger('query_sampler').info('c')
        comps = [LINE.match(l)['component'] for l in self.lines()]
        self.assertEqual(comps, ['sources', 'classifier.seo_score', 'query_sampler'])

    def test_exception_includes_traceback(self):
        try:
            raise ValueError('kaputt')
        except ValueError:
            rat_logging.get_logger('classifier').exception('Unexpected error')
        text = '\n'.join(self.lines())
        self.assertIn('Traceback', text)
        self.assertIn('ValueError: kaputt', text)


class TestLevels(_LogDirTestCase):
    env = {'RAT_LOG_LEVEL': 'WARNING'}

    def test_records_below_level_are_dropped(self):
        log = rat_logging.get_logger('sources')
        log.info('hidden')
        log.error('shown')
        msgs = [LINE.match(l)['msg'] for l in self.lines()]
        self.assertEqual(msgs, ['shown'])


class TestMasking(unittest.TestCase):

    def test_masks_proxy_and_db_credentials(self):
        self.assertEqual(rat_logging.mask_secrets('proxy user1:geheim@1.2.3.4:8080'), 'proxy user1:***@1.2.3.4:8080')
        self.assertEqual(rat_logging.mask_secrets('postgresql://rat:pw123@db/rat3'), 'postgresql://rat:***@db/rat3')

    def test_masks_key_value_pairs(self):
        self.assertEqual(rat_logging.mask_secrets('api_key=abc123'), 'api_key=***')
        self.assertEqual(rat_logging.mask_secrets('{"password": "x9"}'), '{"password": "***"}')
        self.assertEqual(rat_logging.mask_secrets('Authorization: Bearer abc.def'), 'Authorization: Bearer ***')

    def test_masks_known_token_formats(self):
        self.assertEqual(rat_logging.mask_secrets('key sk-abcdefghijkl'), 'key sk-***')
        self.assertEqual(rat_logging.mask_secrets('GOCSPX-abcDEF123'), 'GOCSPX-***')

    def test_leaves_normal_urls_alone(self):
        url = 'https://example.org/path?q=1'
        self.assertEqual(rat_logging.mask_secrets(url), url)


class TestMaskingInFile(_LogDirTestCase):

    def test_secret_never_reaches_file(self):
        rat_logging.get_logger('sources').error('Proxy failed: bob:topsecret@10.0.0.1:3128')
        text = '\n'.join(self.lines())
        self.assertNotIn('topsecret', text)
        self.assertIn('bob:***@10.0.0.1', text)


class TestRetention(unittest.TestCase):

    def test_old_files_are_removed(self):
        with tempfile.TemporaryDirectory() as d:
            old = os.path.join(d, 'rat-backend_2000-01-01.log')
            new = os.path.join(d, 'rat-backend_2099-01-01.log')
            other = os.path.join(d, 'something_else.log')
            for p in (old, new, other):
                open(p, 'w').close()
            past = time.time() - 40 * 86400
            os.utime(old, (past, past))
            os.utime(other, (past, past))
            rat_logging._remove_old_logs(d, 'rat-backend', 30)
            self.assertFalse(os.path.exists(old))
            self.assertTrue(os.path.exists(new))
            self.assertTrue(os.path.exists(other))


class TestCompatibilityLogger(_LogDirTestCase):

    def test_write_to_log_goes_to_central_file(self):
        lib_logger.Logger().write_to_log('Source scraper started')
        m = LINE.match(self.lines()[-1])
        self.assertEqual(m['component'], 'sources')
        self.assertEqual(m['level'], 'INFO')
        self.assertEqual(m['msg'], 'Source scraper started')

    def test_write_to_log_with_level(self):
        lib_logger.Logger().write_to_log('kaputt', level='error')
        self.assertEqual(LINE.match(self.lines()[-1])['level'], 'ERROR')

    def test_datetime_still_exported_for_star_imports(self):
        self.assertIn('datetime', lib_logger.__all__)


if __name__ == '__main__':
    unittest.main()


class TestDriverStacktrace(_LogDirTestCase):
    """Selenium's native ChromeDriver stack trace is removed, the message stays."""

    MSG = ("CDP Network enable failed: Message: no such window: target window already closed\n"
           "from unknown error: web view not found\n"
           "  (Session info: chrome=157.0.8103.39)\n"
           "Stacktrace:\n"
           "        uc_driver!GetHandleVerifier [0x7ff79e9f9cf5+4cf5]\n"
           "        uc_driver!(No symbol) [0x7ff79e8f9540]\n"
           "        KERNEL32!BaseThreadInitThunk [0x7ffca836dda7+17]\n"
           "        ntdll!RtlUserThreadStart [0x7ffca9bbee4c+2c]\n")

    def test_driver_stacktrace_is_removed(self):
        rat_logging.get_logger('sources').error(self.MSG)
        text = '\n'.join(self.lines())
        self.assertIn('target window already closed', text)
        self.assertIn('Session info: chrome=157', text)
        self.assertNotIn('Stacktrace:', text)
        self.assertNotIn('uc_driver!', text)
        self.assertNotIn('ntdll!', text)

    def test_python_traceback_is_kept(self):
        try:
            raise ValueError('kaputt')
        except ValueError:
            rat_logging.get_logger('sources').exception('boom')
        text = '\n'.join(self.lines())
        self.assertIn('Traceback (most recent call last)', text)
        self.assertIn('ValueError: kaputt', text)
