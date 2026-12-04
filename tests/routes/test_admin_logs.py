"""
Log page for super admins (/admin/logs, app/utils/log_viewer.py): only super admins, entries of
frontend and backend merged newest first, filters, multi-line entries, download of known files only.
"""
import re

import pytest

from app import db
from app.models import User
from app.utils import log_viewer as lv

DAY = '2026-11-17'
BACKEND = f"""\
{DAY} 09:00:00 | INFO     | sources       | scraper-01 | pid 11 | Scraper started
{DAY} 09:05:00 | WARNING  | sources       | scraper-01 | pid 11 | Timeout after 300 s: https://example.org/slow
{DAY} 10:00:00 | ERROR    | classifier    | scraper-01 | pid 12 | Error in classification logic: boom
Traceback (most recent call last):
  File "classifier.py", line 3, in classify
ZeroDivisionError: division by zero
{DAY} 11:00:00 | INFO     | classifier    | scraper-02 | pid 13 | Classifier run finished
"""
FRONTEND = f"""\
{DAY} 09:30:00 | INFO     | mail          | rat-web | pid 21 | E-mail sent to a@example.com | Your export is ready
{DAY} 10:30:00 | ERROR    | app           | rat-web | pid 21 | Export job 4 failed
"""


@pytest.fixture
def logs(tmp_path, monkeypatch):
    backend, frontend = tmp_path / 'backend', tmp_path / 'frontend'
    backend.mkdir()
    frontend.mkdir()
    (backend / f'rat-backend_{DAY}.log').write_text(BACKEND, encoding='utf-8')
    (backend / 'rat-backend_2026-11-16.log').write_text(
        '2026-11-16 08:00:00 | INFO     | sources       | scraper-01 | pid 9 | older day\n', encoding='utf-8')
    (frontend / f'rat-frontend_{DAY}.log').write_text(FRONTEND, encoding='utf-8')
    (backend / 'secrets.txt').write_text('not a log file', encoding='utf-8')
    monkeypatch.setenv('RAT_LOG_VIEW_DIRS', f'{backend},{frontend}')
    return tmp_path


@pytest.fixture
def super_admin(app):
    with app.app_context():
        u = User.query.filter_by(email='admin@example.com').first()
        before = u.super_admin
        u.super_admin = True
        db.session.commit()
    yield
    with app.app_context():
        u = User.query.filter_by(email='admin@example.com').first()
        u.super_admin = before
        db.session.commit()


def _page(client, **params):
    r = client.get('/admin/logs', query_string=params)
    assert r.status_code == 200, r.status_code
    return re.sub(r'<[^>]+>', '', r.get_data(as_text=True))     # text only


def test_only_super_admins(app, auth_client, logs):
    assert auth_client.get('/admin/logs').status_code == 403
    assert auth_client.get(f'/admin/logs/file/rat-backend_{DAY}.log').status_code == 403


def test_not_logged_in_is_redirected(app, client, logs):
    assert client.get('/admin/logs').status_code in (302, 401)


def test_newest_day_and_merged_entries(app, auth_client, super_admin, logs):
    html = _page(auth_client)
    assert '6 of 6 entries match' in html
    order = [html.index(t) for t in ('Classifier run finished', 'Export job 4 failed', 'Error in classification',
                                     'E-mail sent to a@example.com', 'Timeout after 300 s', 'Scraper started')]
    assert order == sorted(order)                       # newest first, both files merged
    assert '3 more line(s)' in html and 'ZeroDivisionError' in html
    assert f'{DAY} 10:00:00' in html                        # every row shows its date, not only the time
    assert 'older day' not in html


def test_filters(app, auth_client, super_admin, logs):
    html = _page(auth_client, level='WARNING')
    assert '3 of 6' in html and 'Scraper started' not in html
    html = _page(auth_client, component='classifier')
    assert 'Classifier run finished' in html and 'Timeout after' not in html
    html = _page(auth_client, q='zerodivision')            # text also in the traceback lines
    assert '1 of 6' in html and 'Error in classification logic' in html
    html = _page(auth_client, **{'from': '09:30', 'to': '10:00'})
    assert '2 of 6' in html
    html = _page(auth_client, server='scraper-02')
    assert '1 of 6' in html
    html = _page(auth_client, source='rat-frontend')
    assert 'Export job 4 failed' in html and 'Scraper started' not in html
    html = _page(auth_client, date='2026-11-16')
    assert 'older day' in html


def test_all_levels_again_after_a_level_click(app, auth_client, super_admin, logs):
    # local test 2026-12-04: after a click on "WARNING 6" there was no way back to all levels in that row
    raw = auth_client.get('/admin/logs', query_string={'level': 'WARNING', 'component': 'classifier'}).get_data(as_text=True)
    link = re.search(r'<a href="([^"]+)" title="Show all levels" id="level-all"', raw)
    assert link and 'level=&' in link.group(1).replace('&amp;', '&') + '&' and 'component=classifier' in link.group(1)
    assert '6 of 6' in _page(auth_client, level='')


def test_limit_keeps_the_newest(app, auth_client, super_admin, logs):
    html = _page(auth_client, limit='200')
    assert 'newest 200 shown' not in html
    filters = lv.Filters(limit=2)
    with app.app_context():
        day = lv.read_day(DAY, [], filters)
    assert [e['message'] for e in day['entries']] == ['Classifier run finished', 'Export job 4 failed']
    assert day['matched'] == 6


def test_download_only_known_log_files(app, auth_client, super_admin, logs):
    r = auth_client.get(f'/admin/logs/file/rat-frontend_{DAY}.log')
    assert r.status_code == 200 and b'Export job 4 failed' in r.data
    assert 'attachment' in r.headers['Content-Disposition']
    for name in ('secrets.txt', '..%2F..%2Fapp.py', 'rat-backend_2020-01-01.log'):
        assert auth_client.get(f'/admin/logs/file/{name}').status_code == 404


def test_no_log_files(app, auth_client, super_admin, tmp_path, monkeypatch):
    monkeypatch.setenv('RAT_LOG_VIEW_DIRS', str(tmp_path / 'missing'))
    assert 'No log files found' in _page(auth_client)


def test_very_large_files_are_read_from_the_end(app, logs, monkeypatch):
    monkeypatch.setattr(lv, 'MAX_BYTES_PER_FILE', 200)
    day = lv.read_day(DAY, ['rat-backend'], lv.Filters())
    assert day['truncated'] == [f'rat-backend_{DAY}.log']
    assert day['entries'][0]['message'] == 'Classifier run finished'
    assert 'Scraper started' not in [e['message'] for e in day['entries']]


def test_dashboard_links_to_the_logs(app, auth_client, super_admin):
    assert '/admin/logs' in auth_client.get('/dashboard').get_data(as_text=True)
