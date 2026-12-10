"""
flask --app app check-setup: checks an installation after an update (UPGRADE.md).
The storage service is simulated; the test database (SQLite) has no migration version.
"""
from unittest.mock import patch

import requests

from app import cli


class _Resp:
    def __init__(self, status):
        self.status_code = status


def _storage(version='new', key='right-key'):
    """Fake storage service: '/' 200; /download 401 without/with wrong key (new) or 404 (old)."""
    def get(url, headers=None, timeout=None):
        if url.endswith('/'):
            return _Resp(200)
        if version == 'old':
            return _Resp(404)
        return _Resp(404 if (headers or {}).get('X-API-Key') == key else 401)
    return get


def _run(app, tmp_path, get, **config):
    settings = {'STORAGE_BASE_URL': 'https://storage.example.org', 'API_UPLOAD_KEY': 'right-key',
                'STORAGE_FOLDER': '', 'EXPORT_FOLDER': str(tmp_path / 'exports'),
                'RAT_BASE_URL': 'https://rat.example.org', **config}
    old = {k: app.config.get(k) for k in settings}
    app.config.update(settings)
    try:
        with app.app_context(), patch.object(requests, 'get', side_effect=get):
            return {(s, t, m) for s, t, m in cli._check_results()}
    finally:
        app.config.update(old)


def _topic(results, topic):
    return sorted((s, m) for s, t, m in results if t == topic)


def test_current_storage_with_matching_key(app, tmp_path):
    res = _run(app, tmp_path, _storage())
    assert [s for s, _ in _topic(res, 'storage')] == ['ok', 'ok']
    assert _topic(res, 'exports')[0][0] == 'ok'
    assert _topic(res, 'extension')[0][0] == 'ok'


def test_storage_rejecting_the_key(app, tmp_path):
    res = _run(app, tmp_path, _storage(key='other-key'))
    assert ('fail', 'the storage service rejects API_UPLOAD_KEY: the keys differ') in _topic(res, 'storage')


def test_old_storage_service_is_a_warning(app, tmp_path):
    res = _run(app, tmp_path, _storage(version='old'))
    assert [s for s, _ in _topic(res, 'storage')] == ['warn']
    assert 'old version' in _topic(res, 'storage')[0][1]


def test_placeholder_key_and_unreachable_storage(app, tmp_path):
    def down(url, headers=None, timeout=None):
        raise requests.ConnectionError()
    res = _run(app, tmp_path, down, API_UPLOAD_KEY='your_api_key')
    messages = [m for s, m in _topic(res, 'storage') if s == 'fail']
    assert any('placeholder' in m for m in messages)
    assert any('not reachable' in m for m in messages)


def test_database_without_migration_version(app, tmp_path):
    res = _run(app, tmp_path, _storage())
    assert ('fail', 'no migration version recorded: run  flask --app app db upgrade') \
        in _topic(res, 'database')


def test_missing_mail_link_is_a_warning(app, tmp_path):
    res = _run(app, tmp_path, _storage(), RAT_BASE_URL='')
    assert _topic(res, 'mail link')[0][0] == 'warn'


def test_command_exits_with_1_on_problems(app, tmp_path):
    with patch.object(requests, 'get', side_effect=_storage()), \
         patch.dict(app.config, {'EXPORT_FOLDER': str(tmp_path / 'exports'), 'API_UPLOAD_KEY': 'right-key',
                                 'STORAGE_BASE_URL': 'https://storage.example.org'}):
        result = app.test_cli_runner().invoke(args=['check-setup'])
    assert result.exit_code == 1                      # the SQLite test database has no migration version
    assert 'FAIL  database' in result.output
    assert 'problem(s)' in result.output


def test_placeholder_mail_sender_is_a_warning(app, tmp_path):
    # local Docker test 2026-12-09: docker/web.env had an empty SECURITY_EMAIL_SENDER; the "export ready" e-mail
    # then failed in the export worker ("The message does not specify a sender")
    res = _run(app, tmp_path, _storage(), SECURITY_EMAIL_SENDER='noreply@yourdomain.com')
    assert any(s == 'warn' and 'SECURITY_EMAIL_SENDER is not set' in m for s, m in _topic(res, 'mail'))
    res = _run(app, tmp_path, _storage(), SECURITY_EMAIL_SENDER='rat@rat-software.org')
    assert not any('SECURITY_EMAIL_SENDER' in m for s, m in _topic(res, 'mail'))


def test_storage_is_checked_the_internal_way(app, tmp_path, monkeypatch):
    # Docker: STORAGE_BASE_URL is the public address (browser), STORAGE_INTERNAL_URL the way the server goes
    monkeypatch.setenv('STORAGE_BASE_URL', 'https://rat.example.org/storage')
    monkeypatch.setenv('STORAGE_INTERNAL_URL', 'http://storage:5001')
    asked = []

    def get(url, headers=None, timeout=None):
        asked.append(url)
        return _storage()(url, headers, timeout)

    res = _run(app, tmp_path, get, STORAGE_BASE_URL='https://rat.example.org/storage')
    assert asked and all(u.startswith('http://storage:5001/') for u in asked)
    assert ('ok', 'https://rat.example.org/storage is reachable and up to date') in _topic(res, 'storage')


# ---- drop-old-tables -------------------------------------------------------------------------------------------

def test_old_tables_are_only_shown_without_yes_and_removed_with_it(app):
    # local migration rehearsal 2026-12-10: the live database still had 19 tables and 4 columns of an old RAT
    # version that no code uses
    from sqlalchemy import inspect, text
    from app import db
    with app.app_context():
        with db.engine.begin() as conn:
            conn.execute(text('CREATE TABLE monitoring (id INTEGER PRIMARY KEY)'))
            conn.execute(text('CREATE TABLE result_ai_backup_2209 (id INTEGER)'))
            conn.execute(text('INSERT INTO result_ai_backup_2209 VALUES (1), (2)'))
            conn.execute(text('ALTER TABLE study ADD COLUMN studytype INTEGER'))
    try:
        out = app.test_cli_runner().invoke(args=['drop-old-tables']).output
        assert 'old table:  result_ai_backup_2209 (2 rows)' in out and 'old column: study.studytype' in out
        assert 'Nothing changed' in out
        with app.app_context():
            assert 'monitoring' in inspect(db.engine).get_table_names()
        out = app.test_cli_runner().invoke(args=['drop-old-tables', '--yes']).output
        assert 'Removed 2 table(s) and 1 column(s)' in out
        with app.app_context():
            insp = inspect(db.engine)
            assert not {'monitoring', 'result_ai_backup_2209'} & set(insp.get_table_names())
            assert 'studytype' not in {c['name'] for c in insp.get_columns('study')}
            assert 'study' in insp.get_table_names()                      # the current tables stay
        assert 'No tables or columns of old RAT versions' in app.test_cli_runner().invoke(args=['drop-old-tables']).output
    finally:
        with app.app_context(), db.engine.begin() as conn:
            conn.execute(text('DROP TABLE IF EXISTS monitoring'))
            conn.execute(text('DROP TABLE IF EXISTS result_ai_backup_2209'))


def test_drop_old_tables_never_touches_what_the_code_uses(app, monkeypatch):
    from app import cli as rat_cli
    monkeypatch.setattr(rat_cli, 'OLD_TABLES', ('study',))
    result = app.test_cli_runner().invoke(args=['drop-old-tables', '--yes'])
    assert result.exit_code != 0 and 'refused: still used by app/models.py: study' in result.output


def test_the_test_e_mail_is_sent_from_the_configured_sender(app, tmp_path):
    # test server 2026-12-10: "check-setup --mail-to" failed with "The message does not specify a sender and a
    # default sender has not been configured"; the other e-mails of RAT name SECURITY_EMAIL_SENDER
    from app import mail
    settings = {'MAIL_SERVER': 'smtp.example.org', 'MAIL_PASSWORD': 'x', 'MAIL_SIMULATE': False,
                'SECURITY_EMAIL_SENDER': 'RAT Test <noreply@rat-software.org>', 'STORAGE_BASE_URL': '',
                'EXPORT_FOLDER': str(tmp_path / 'exports')}
    old = {k: app.config.get(k) for k in settings}
    app.config.update(settings)
    try:
        with app.app_context(), mail.record_messages() as sent:
            results = cli._check_results(mail_to='me@example.org')
        assert ('ok', 'mail', 'test e-mail sent to me@example.org') in results
        assert [m.sender for m in sent] == ['RAT Test <noreply@rat-software.org>']
    finally:
        app.config.update(old)


def test_e_mails_without_a_sender_take_the_rat_sender():
    import config
    assert config.Config.MAIL_DEFAULT_SENDER == config.Config.SECURITY_EMAIL_SENDER
