"""
rat-backend/rat_settings.py: environment variables point the backend to another database and storage (local
tests with start-local.ps1 -Backend) without changing config_db.ini / config_sources.ini.
"""
import importlib.util
import json
import os
import sys

BACKEND = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'rat-backend')
if BACKEND not in sys.path:
    sys.path.insert(0, BACKEND)

from rat_settings import with_overrides  # noqa: E402


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(BACKEND, *rel.split('/')))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_without_variables_nothing_changes(monkeypatch):
    for v in ('RAT_DB_NAME', 'RAT_DB_HOST', 'RAT_DB_PORT', 'RAT_STORAGE_URL', 'RAT_STORAGE_API_KEY', 'RAT_JOB_SERVER'):
        monkeypatch.delenv(v, raising=False)
    data = {'database': 'rat', 'host': 'h'}
    assert with_overrides('/x/config/config_db.ini', dict(data)) == data


def test_variables_win(monkeypatch):
    monkeypatch.setenv('RAT_DB_NAME', 'rat_update_test')
    monkeypatch.setenv('RAT_STORAGE_URL', 'http://127.0.0.1:5001')
    monkeypatch.setenv('RAT_STORAGE_API_KEY', 'k')
    monkeypatch.setenv('RAT_JOB_SERVER', 'local_test')
    assert with_overrides('config_db.ini', {'database': 'rat', 'host': 'h'}) == {'database': 'rat_update_test', 'host': 'h'}
    assert with_overrides('config_sources.ini', {'storage-url': 'x', 'api-key': 'y', 'job_server': 'z', 'counter': 5}) == \
        {'storage-url': 'http://127.0.0.1:5001', 'api-key': 'k', 'job_server': 'local_test', 'counter': 5}
    assert with_overrides('other.json', {'database': 'rat'}) == {'database': 'rat'}


def test_both_helpers_apply_them(monkeypatch, tmp_path):
    monkeypatch.setenv('RAT_DB_NAME', 'rat_update_test')
    cfg = tmp_path / 'config_db.ini'
    cfg.write_text(json.dumps({'database': 'rat', 'user': 'u'}), encoding='utf-8')
    for name, rel in (('src_helper', 'sources/libs/lib_helper.py'), ('clf_helper', 'classifier/libs/lib_helper.py')):
        helper = _load(name, rel).Helper()
        assert helper.file_to_dict(str(cfg))['database'] == 'rat_update_test', rel


def test_other_readers_use_them():
    for rel in ('rat_logging.py', 'query_sampler/db.py', 'classifier/classifier_runner.py', 'backend_controller_stop.py'):
        text = open(os.path.join(BACKEND, *rel.split('/')), encoding='utf-8').read()
        assert 'from rat_settings import with_overrides' in text, rel
