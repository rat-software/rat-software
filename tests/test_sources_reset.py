"""
Unit tests for rat-backend/sources/sources_reset.py

SourcesReset.reset(db, job_server)
    Iterates pending sources from db.get_sources_pending(job_server).
    Each row is (composite_id, source_id), e.g. ('result_ai_source:292', 99).
    composite_id is split via db._parse_id() into (fk_column, real_id).
    For each entry:
      - If source_id is truthy:
          writes to logger, increments counter (keyed by the raw composite_id),
          calls reset_result_source, calls delete_source_pending.
      - If source_id is falsy:
          writes to logger, increments counter (keyed by the raw composite_id),
          calls update_result_source_result (NOT delete_result_source_pending).
    Always calls db.update_sources_failed(job_server) at the end.
"""

import importlib.util
import os
import sys
import types
import logging
import unittest
from unittest.mock import MagicMock, call, patch

# ── Stub libs (imported at module level via from libs.X import *) ─────────────
_SOURCES_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    'rat-backend', 'sources',
)

_libs_pkg = types.ModuleType('libs')
_libs_pkg.__path__ = [os.path.join(_SOURCES_DIR, 'libs')]
sys.modules.setdefault('libs', _libs_pkg)

for _stub_name, _attr in [
    ('libs.lib_logger', 'Logger'),
    ('libs.lib_helper', 'Helper'),
    ('libs.lib_db',     'DB'),
]:
    if _stub_name not in sys.modules:
        _m = types.ModuleType(_stub_name)
        setattr(_m, _attr, type(_attr, (), {}))
        sys.modules[_stub_name] = _m
        setattr(_libs_pkg, _stub_name.split('.')[-1], _m)

# ── Load module ───────────────────────────────────────────────────────────────
_spec = importlib.util.spec_from_file_location(
    'sources_reset', os.path.join(_SOURCES_DIR, 'sources_reset.py')
)
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)
sys.modules['sources_reset'] = _mod

from sources_reset import SourcesReset

_JOB_SERVER = 'worker-1'


# ── Helpers ───────────────────────────────────────────────────────────────────

def _parse_id(composite_id):
    """Mirrors libs.lib_db.DB._parse_id's real splitting logic."""
    if isinstance(composite_id, str) and ':' in composite_id:
        fk_column, real_id = composite_id.split(':')
        return fk_column, int(real_id)
    return 'result', int(composite_id)


def _make_db(pending=None, counter=3):
    db = MagicMock()
    db.get_sources_pending.return_value       = pending or []
    db.get_source_counter_result.return_value = counter
    db._parse_id.side_effect                  = _parse_id
    return db


def _make_logger():
    return MagicMock()


def _pending_row(composite_id='result:5', source_id=99):
    """Build a fake pending-source tuple (composite_id, source_id), as returned by get_sources_pending."""
    return (composite_id, source_id)


class _LogCapture(logging.Handler):
    """Collects messages written to the central backend log ('rat' logger)."""
    def __init__(self):
        super().__init__()
        self.messages = []

    def emit(self, record):
        self.messages.append(record.getMessage())


def _run(pending=None, counter=3):
    db      = _make_db(pending=pending, counter=counter)
    logger  = _make_logger()
    capture = _LogCapture()
    rat_logger = logging.getLogger('rat')
    rat_logger.addHandler(capture)
    try:
        SourcesReset(db, logger).reset(db, _JOB_SERVER)
    finally:
        rat_logger.removeHandler(capture)
    return db, logger, capture.messages


# ═════════════════════════════════════════════════════════════════════════════
# Initialisation
# ═════════════════════════════════════════════════════════════════════════════

class TestSourcesResetInit(unittest.TestCase):

    def test_instantiation_succeeds(self):
        sr = SourcesReset(_make_db(), _make_logger())
        self.assertIsInstance(sr, SourcesReset)

    def test_db_stored_as_attribute(self):
        db = _make_db()
        sr = SourcesReset(db, _make_logger())
        self.assertIs(sr.db, db)

    def test_logger_stored_as_attribute(self):
        logger = _make_logger()
        sr = SourcesReset(_make_db(), logger)
        self.assertIs(sr.logger, logger)


# ═════════════════════════════════════════════════════════════════════════════
# reset() — DB entry point
# ═════════════════════════════════════════════════════════════════════════════

class TestSourcesResetDbCalls(unittest.TestCase):

    def test_get_sources_pending_called_with_job_server(self):
        db, _, _ = _run()
        db.get_sources_pending.assert_called_once_with(_JOB_SERVER)

    def test_update_sources_failed_always_called(self):
        db, _, _ = _run()
        db.update_sources_failed.assert_called_once_with(_JOB_SERVER)

    def test_update_sources_failed_called_when_no_pending(self):
        db, _, _ = _run(pending=[])
        db.update_sources_failed.assert_called_once()


# ═════════════════════════════════════════════════════════════════════════════
# reset() — source_id is truthy
# ═════════════════════════════════════════════════════════════════════════════

class TestSourcesResetWithSourceId(unittest.TestCase):

    def setUp(self):
        row          = _pending_row(composite_id='result:5', source_id=99)
        self.db, self.logger, self.logs = _run(pending=[row], counter=3)

    def test_reset_is_logged(self):
        self.assertTrue(self.logs)

    def test_log_contains_source_id(self):
        self.assertTrue(any('99' in m for m in self.logs))

    def test_get_source_counter_result_called_with_composite_id(self):
        self.db.get_source_counter_result.assert_called_once_with('result:5')

    def test_counter_incremented_by_one(self):
        args = self.db.reset_result_source.call_args[0]
        # counter is the second positional arg
        self.assertEqual(args[1], 4)   # counter=3 + 1

    def test_reset_result_source_called_with_source_id(self):
        args = self.db.reset_result_source.call_args[0]
        self.assertIn(99, args)

    def test_reset_result_source_progress_is_zero(self):
        args = self.db.reset_result_source.call_args[0]
        self.assertEqual(args[0], 0)

    def test_delete_source_pending_called_with_source_id(self):
        args = self.db.delete_source_pending.call_args[0]
        self.assertIn(99, args)

    def test_delete_source_pending_progress_is_zero(self):
        args = self.db.delete_source_pending.call_args[0]
        self.assertEqual(args[1], 0)

    def test_delete_result_source_pending_not_called(self):
        self.db.delete_result_source_pending.assert_not_called()

    def test_processes_multiple_rows(self):
        rows = [
            _pending_row(composite_id='result:1', source_id=10),
            _pending_row(composite_id='result:2', source_id=20),
        ]
        db, _, _ = _run(pending=rows)
        self.assertEqual(db.reset_result_source.call_count, 2)
        self.assertEqual(db.delete_source_pending.call_count, 2)


# ═════════════════════════════════════════════════════════════════════════════
# reset() — source_id is falsy (None / 0)
# ═════════════════════════════════════════════════════════════════════════════

class TestSourcesResetWithoutSourceId(unittest.TestCase):

    def setUp(self):
        row = _pending_row(composite_id='result_ai_source:77', source_id=None)
        self.db, self.logger, self.logs = _run(pending=[row], counter=3)

    def test_reset_is_logged(self):
        self.assertTrue(any('result_ai_source:77' in m for m in self.logs))

    def test_update_result_source_result_called_with_composite_id(self):
        args = self.db.update_result_source_result.call_args[0]
        self.assertEqual(args[0], 'result_ai_source:77')

    def test_update_result_source_result_progress_is_zero(self):
        args = self.db.update_result_source_result.call_args[0]
        self.assertEqual(args[1], 0)

    def test_update_result_source_result_counter_incremented_by_one(self):
        args = self.db.update_result_source_result.call_args[0]
        self.assertEqual(args[2], 4)   # counter=3 + 1

    def test_reset_result_source_not_called(self):
        self.db.reset_result_source.assert_not_called()

    def test_delete_source_pending_not_called(self):
        self.db.delete_source_pending.assert_not_called()

    def test_delete_result_source_pending_not_called(self):
        self.db.delete_result_source_pending.assert_not_called()

    def test_get_source_counter_result_called_with_composite_id(self):
        self.db.get_source_counter_result.assert_called_once_with('result_ai_source:77')


# ═════════════════════════════════════════════════════════════════════════════
# reset() — call ordering
# ═════════════════════════════════════════════════════════════════════════════

class TestSourcesResetCallOrder(unittest.TestCase):

    def test_update_sources_failed_called_after_loop(self):
        call_order = []
        db     = MagicMock()
        logger = MagicMock()
        db._parse_id.side_effect                  = _parse_id
        db.get_sources_pending.return_value       = [_pending_row(composite_id='result:1', source_id=1)]
        db.get_source_counter_result.return_value = 0
        db.reset_result_source.side_effect        = lambda *a: call_order.append('reset')
        db.update_sources_failed.side_effect      = lambda *a: call_order.append('update_failed')

        with patch('builtins.print'):
            SourcesReset(db, logger).reset(db, _JOB_SERVER)

        self.assertEqual(call_order, ['reset', 'update_failed'])


if __name__ == '__main__':
    unittest.main()
