"""
Central log in the database (rat-backend/rat_logging.py, DatabaseLogHandler): lines are written in
batches by a background thread, secrets are masked, tracebacks go into the details, an unreachable
database never blocks or breaks the process (lines are kept and retried, overflow is counted and
reported), a missing table switches database logging off, a forked child starts empty, the rest is
written at exit, old rows are removed.
"""
import logging
import os
import sys
import time
from datetime import datetime

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'rat-backend'))
import rat_logging  # noqa: E402
from rat_logging import DatabaseLogHandler  # noqa: E402


class FakeDb:
    """DB-API stand-in: records rows; can be switched to fail or to report a missing table."""
    def __init__(self):
        self.rows, self.deletes, self.connects, self.fail, self.missing = [], [], 0, False, False

    def connect(self):
        self.connects += 1
        if self.fail:
            raise ConnectionError('could not connect to server')
        return FakeConn(self)


class MissingTable(Exception):
    pgcode = '42P01'


class FakeConn:
    def __init__(self, fake):
        self.fake, self.pending, self.closed = fake, [], False

    def cursor(self):
        return self

    def executemany(self, sql, rows):
        if self.fake.missing:
            raise MissingTable('relation "log_entry" does not exist')
        if self.fake.fail:
            raise ConnectionError('server closed the connection unexpectedly')
        assert sql.startswith('INSERT INTO log_entry')
        self.pending.extend(rows)

    def execute(self, sql, params):
        assert sql.startswith('DELETE FROM log_entry WHERE logged_at <')
        self.fake.deletes.append(params[0])

    def commit(self):
        self.fake.rows.extend(self.pending)
        self.pending = []

    def close(self):
        self.closed = True


def make_logger(handler, name='rat.sources'):
    log = logging.getLogger(name + str(id(handler)))
    log.handlers = []
    log.propagate = False
    log.setLevel(logging.DEBUG)

    class Ctx(logging.Filter):
        def filter(self, record):
            record.component, record.server = 'sources', 'scraper-01'
            return True
    handler.addFilter(Ctx())
    log.addHandler(handler)
    return log


def wait_for(cond, seconds=3):
    end = time.time() + seconds
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


@pytest.fixture
def fake():
    return FakeDb()


def test_lines_are_written_in_the_background(fake):
    h = DatabaseLogHandler(fake.connect, 'rat-backend', flush_seconds=0.05)
    log = make_logger(h)
    log.info('Scraping %s', 'https://example.org')
    log.warning('Timeout after 300 s')
    assert wait_for(lambda: len(fake.rows) == 2)
    logged_at, level, component, server, pid, source, message, details = fake.rows[0]
    assert (level, component, server, pid, source, message, details) == \
        ('INFO', 'sources', 'scraper-01', os.getpid(), 'rat-backend', 'Scraping https://example.org', None)
    assert abs((datetime.utcnow() - logged_at).total_seconds()) < 60          # UTC
    assert fake.connects == 1                                                  # one connection is reused
    h.close()


def test_secrets_masked_and_traceback_in_details(fake):
    h = DatabaseLogHandler(fake.connect, 'rat-backend', flush_seconds=0.05)
    log = make_logger(h)
    log.info('proxy http://user:hunter2@1.2.3.4:8000 api_key=abcdef123')
    try:
        1 / 0
    except ZeroDivisionError:
        log.exception('Classifier failed')
    assert wait_for(lambda: len(fake.rows) == 2)
    assert 'hunter2' not in fake.rows[0][6] and 'abcdef123' not in fake.rows[0][6]
    assert fake.rows[1][6] == 'Classifier failed'
    assert fake.rows[1][7].startswith('Traceback (most recent call last):') and 'ZeroDivisionError' in fake.rows[1][7]
    h.close()


def test_unreachable_database_keeps_lines_and_retries(fake, monkeypatch):
    monkeypatch.setattr(DatabaseLogHandler, 'RETRY_SECONDS', 0.2)
    fake.fail = True
    h = DatabaseLogHandler(fake.connect, 'rat-backend', flush_seconds=0.05)
    log = make_logger(h)
    t = time.time()
    for i in range(5):
        log.error('line %d', i)
    assert time.time() - t < 0.5                      # logging never waits for the database
    assert wait_for(lambda: fake.connects >= 1)
    assert fake.rows == []
    fake.fail = False
    assert wait_for(lambda: len(fake.rows) == 5)
    assert [r[6] for r in fake.rows] == [f'line {i}' for i in range(5)]   # order kept, nothing lost
    h.close()


def test_full_queue_drops_oldest_and_reports_it(fake, monkeypatch):
    monkeypatch.setattr(DatabaseLogHandler, 'RETRY_SECONDS', 0.1)
    fake.fail = True
    h = DatabaseLogHandler(fake.connect, 'rat-backend', flush_seconds=0.05, max_queue=10)
    log = make_logger(h)
    for i in range(25):
        log.info('line %d', i)
    fake.fail = False
    assert wait_for(lambda: any(r[2] == 'logging' for r in fake.rows))
    assert wait_for(lambda: len([r for r in fake.rows if r[2] != 'logging']) == 10)
    kept = [r[6] for r in fake.rows if r[2] != 'logging']
    assert kept == [f'line {i}' for i in range(15, 25)]                   # the newest are kept
    note = next(r for r in fake.rows if r[2] == 'logging')
    assert note[1] == 'WARNING' and note[6].startswith('15 log line(s) were not written to the database')
    h.close()


def test_missing_table_switches_database_logging_off(fake, capsys):
    fake.missing = True
    h = DatabaseLogHandler(fake.connect, 'rat-backend', flush_seconds=0.05)
    log = make_logger(h)
    log.info('x')
    assert wait_for(lambda: h.disabled)
    assert 'table log_entry is missing' in capsys.readouterr().err
    log.info('y')                                     # no error, nothing queued
    assert len(h._queue) == 0
    h.close()


def test_rest_is_written_at_exit(fake):
    h = DatabaseLogHandler(fake.connect, 'rat-backend', flush_seconds=60)   # the thread would wait a minute
    log = make_logger(h)
    log.info('last words')
    h.flush_at_exit()
    assert [r[6] for r in fake.rows] == ['last words']
    h.close()


def test_forked_child_starts_with_empty_queue(fake, monkeypatch):
    h = DatabaseLogHandler(fake.connect, 'rat-backend', flush_seconds=60)
    log = make_logger(h)
    log.info('parent line')
    parent_conn = h._conn
    monkeypatch.setattr(os, 'getpid', lambda: 999999)     # as in a child after fork
    log.info('child line')
    assert [r[6] for r in h._queue] == ['child line']
    assert h._conn is None or h._conn is not parent_conn
    h.flush_at_exit()
    assert [r[6] for r in fake.rows] == ['child line']


def test_old_rows_are_removed_once_an_hour(fake):
    h = DatabaseLogHandler(fake.connect, 'rat-backend', retention_days=30, flush_seconds=60)
    log = make_logger(h)
    log.info('a')
    h.flush_at_exit()
    log.info('b')
    h.flush_at_exit()
    assert len(fake.deletes) == 1
    age = datetime.utcnow() - fake.deletes[0]
    assert 29.9 < age.total_seconds() / 86400 < 30.1


def test_setup_logging_adds_the_handler_only_when_enabled(monkeypatch, tmp_path):
    monkeypatch.setenv('RAT_LOG_DIR', str(tmp_path))
    monkeypatch.setattr(rat_logging, '_db_connector', lambda dsn=None: FakeDb().connect)
    monkeypatch.setenv('RAT_DB_LOG', 'false')
    root = rat_logging.setup_logging(force=True)
    assert not any(isinstance(h, DatabaseLogHandler) for h in root.handlers)
    monkeypatch.setenv('RAT_DB_LOG', 'true')
    monkeypatch.setenv('RAT_DB_LOG_LEVEL', 'WARNING')
    root = rat_logging.setup_logging(force=True)
    handlers = [h for h in root.handlers if isinstance(h, DatabaseLogHandler)]
    assert len(handlers) == 1 and handlers[0].level == logging.WARNING and handlers[0].source == 'rat-backend'
    monkeypatch.setenv('RAT_DB_LOG', 'false')
    rat_logging.setup_logging(force=True)                 # back to the test default


def test_connector_from_frontend_uri_and_placeholder_config(monkeypatch, tmp_path):
    assert rat_logging._db_connector('sqlite:///:memory:') is None
    assert callable(rat_logging._db_connector('postgresql+psycopg2://u:p@localhost/rat'))
    cfg = tmp_path / 'config_db.ini'
    cfg.write_text('{"database": "your_db", "user": "your_db_user"}', encoding='utf-8')
    monkeypatch.setattr(rat_logging, 'CONFIG_DB_FILE', str(cfg))
    assert rat_logging._db_connector() is None             # template values: no database logging
    monkeypatch.setattr(rat_logging, 'CONFIG_DB_FILE', str(tmp_path / 'missing.ini'))
    assert rat_logging._db_connector() is None


def test_migration_matches_the_model():
    src = open(os.path.join(os.path.dirname(__file__), '..', 'rat-frontend', 'migrations', 'versions',
                            '0010_log_entry.py'), encoding='utf-8').read()
    for column in ('logged_at TIMESTAMP', 'level VARCHAR(10)', 'component VARCHAR(60)', 'server VARCHAR(120)',
                   'pid INTEGER', 'source VARCHAR(30)', 'message TEXT', 'details TEXT'):
        assert column in src
    assert "down_revision = '0009_classifier_versions'" in src
    assert 'ix_log_entry_logged_at' in src
    assert DatabaseLogHandler.INSERT.startswith(
        'INSERT INTO log_entry (logged_at, level, component, server, pid, source, message, details)')
