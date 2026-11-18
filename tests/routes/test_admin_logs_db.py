"""
Log page with the central log in the database (table log_entry, all servers): default view when it
has lines, the same filters as for the files, times shown in local time, download of a day,
switch to the log files of this server.
"""
import re
from datetime import datetime, timedelta, timezone

import pytest

from app import db
from app.models import LogEntry
from app.utils import log_viewer as lv

from .test_admin_logs import super_admin, logs  # noqa: F401  (fixtures)

DAY = '2026-11-17'


def utc(local_text):
    """'2026-11-17 09:00:00' local time of this machine -> naive UTC as stored by the handler."""
    return datetime.strptime(local_text, '%Y-%m-%d %H:%M:%S').astimezone(timezone.utc).replace(tzinfo=None)


ROWS = [
    ('2026-11-17 09:00:00', 'INFO', 'sources', 'scraper-01', 'rat-backend', 'Scraper started', None),
    ('2026-11-17 09:05:00', 'WARNING', 'sources', 'scraper-02', 'rat-backend', 'Timeout after 300 s: https://example.org/slow', None),
    ('2026-11-17 10:00:00', 'ERROR', 'classifier', 'scraper-03', 'rat-backend', 'Error in classification logic: boom',
     'Traceback (most recent call last):\n  File "classifier.py", line 3\nZeroDivisionError: division by zero'),
    ('2026-11-17 10:30:00', 'ERROR', 'app', 'rat-web', 'rat-frontend', 'Export job 4 failed', None),
    ('2026-11-17 11:00:00', 'INFO', 'mail', 'rat-web', 'rat-frontend', 'E-mail sent to a@example.com | 100% done_x', None),
    ('2026-11-16 23:59:00', 'INFO', 'sources', 'scraper-01', 'rat-backend', 'day before', None),
    ('2026-11-18 00:00:00', 'INFO', 'sources', 'scraper-01', 'rat-backend', 'day after', None),
]


@pytest.fixture
def db_logs(app):
    with app.app_context():
        for t, level, comp, server, source, msg, details in ROWS:
            db.session.add(LogEntry(logged_at=utc(t), level=level, component=comp, server=server, pid=7,
                                    source=source, message=msg, details=details))
        db.session.commit()
    yield
    with app.app_context():
        LogEntry.query.delete()
        db.session.commit()


def _page(client, **params):
    r = client.get('/admin/logs', query_string=params)
    assert r.status_code == 200, r.status_code
    return re.sub(r'<[^>]+>', '', r.get_data(as_text=True))


def test_database_is_the_default_and_shows_all_servers(app, auth_client, super_admin, db_logs):
    html = _page(auth_client, date=DAY)
    assert 'Database (all servers)' in html
    assert '5 of 5 entries match' in html                      # local day boundaries respected
    assert 'day before' not in html and 'day after' not in html
    order = [html.index(t) for t in ('E-mail sent', 'Export job 4 failed', 'Error in classification', 'Timeout after', 'Scraper started')]
    assert order == sorted(order)                              # newest first
    for server in ('scraper-01', 'scraper-02', 'scraper-03', 'rat-web'):
        assert server in html
    assert '09:05:00' in html                                  # shown in local time again
    assert '3 more line(s)' in html and 'ZeroDivisionError' in html


def test_days_list_from_oldest_line_to_today(app, db_logs):
    with app.app_context():
        dates = lv.db_dates()
    assert dates[0] == max(datetime.now().strftime('%Y-%m-%d'), '2026-11-18')
    assert dates[-1] == '2026-11-16'
    assert DAY in dates


@pytest.mark.parametrize('params, expected', [
    ({'level': 'WARNING'}, {'Timeout after', 'Error in classification', 'Export job 4 failed'}),
    ({'level': 'ERROR', 'source': 'rat-backend'}, {'Error in classification'}),
    ({'component': 'sources'}, {'Scraper started', 'Timeout after'}),
    ({'server': 'scraper-02'}, {'Timeout after'}),
    ({'q': 'ZERODIVISION'}, {'Error in classification'}),           # text also in the details, any case
    ({'q': '100%'}, {'E-mail sent'}),                               # % is literal, no wildcard
    ({'q': '0%'}, {'E-mail sent'}),
    ({'q': 'done_x'}, {'E-mail sent'}),
    ({'q': 'e_ror'}, set()),                                        # _ is literal too
    ({'from': '09:05', 'to': '10:00'}, {'Timeout after', 'Error in classification'}),
])
def test_filters(app, auth_client, super_admin, db_logs, params, expected):
    html = _page(auth_client, date=DAY, **params)
    shown = {t for t in ('Scraper started', 'Timeout after', 'Error in classification', 'Export job 4 failed', 'E-mail sent')
             if t in html.split('No entries match')[0].split('entries match', 1)[-1]}
    assert shown == expected


def test_limit(app, auth_client, super_admin, db_logs):
    with app.app_context():
        day = lv.read_db_day(DAY, [], lv.Filters(limit=2))
    assert day['matched'] == 5 and day['total'] == 5
    assert [e['message'][:12] for e in day['entries']] == ['E-mail sent ', 'Export job 4']
    assert day['counts']['server']['rat-web'] == 2


def test_download_of_a_day(app, auth_client, super_admin, db_logs):
    r = auth_client.get(f'/admin/logs/db/{DAY}.log')
    assert r.status_code == 200
    assert 'rat-all-servers_2026-11-17.log' in r.headers['Content-Disposition']
    text = r.get_data(as_text=True)
    lines = text.splitlines()
    assert lines[0].startswith('2026-11-17 09:00:00 | INFO     | sources       | scraper-01 | pid 7 | Scraper started')
    assert 'ZeroDivisionError: division by zero' in text
    assert 'day before' not in text
    assert lv.LINE_RE.match(lines[0])                           # same format as the files
    only_frontend = auth_client.get(f'/admin/logs/db/{DAY}.log', query_string={'source': 'rat-frontend'}).get_data(as_text=True)
    assert 'Scraper started' not in only_frontend and 'Export job 4 failed' in only_frontend
    assert auth_client.get('/admin/logs/db/2020-01-01.log').status_code == 404


def test_download_only_for_super_admins(app, auth_client, db_logs):
    assert auth_client.get(f'/admin/logs/db/{DAY}.log').status_code == 403


def test_switch_to_files(app, auth_client, super_admin, db_logs, logs):
    html = _page(auth_client, store='files', date=DAY)
    assert '6 of 6 entries match' in html                       # the files of test_admin_logs
    assert 'Log files (this server)' in html


def test_files_when_database_is_empty(app, auth_client, super_admin, logs):
    html = _page(auth_client, date=DAY)
    assert 'Database (all servers): empty' in html
    assert '6 of 6 entries match' in html
    assert _page(auth_client, store='db', date=DAY).count('6 of 6 entries match') == 1   # falls back to the files
