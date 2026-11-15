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
