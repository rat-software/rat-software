"""
Classifier regressions from the local test (2026-11-20):

* seo_score must load its own libs/indicators.py. geo_score/libs/ also has an indicators.py; with both libs folders
  on sys.path, "from indicators import *" got the geo one when geo_score ran first ("name 'identify_plugins' is
  not defined" for every result).
* The classifier's storage helper must use RAT_STORAGE_URL / RAT_STORAGE_API_KEY like the rest of the backend,
  otherwise it signs its tickets with the key of config_sources.ini and the local storage answers 403.
"""
import ast
import importlib.util
import json
import os
import subprocess
import sys
from unittest.mock import mock_open, patch

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BACKEND = os.path.join(ROOT, 'rat-backend')
CLASSIFIERS = os.path.join(BACKEND, 'classifier', 'classifiers')


def test_seo_score_does_not_import_a_module_called_indicators():
    tree = ast.parse(open(os.path.join(CLASSIFIERS, 'seo_score', 'seo_score.py'), encoding='utf-8').read())
    plain = [n for n in ast.walk(tree)
             if (isinstance(n, ast.ImportFrom) and n.module == 'indicators')
             or (isinstance(n, ast.Import) and any(a.name == 'indicators' for a in n.names))]
    assert plain == []


def test_seo_indicators_define_identify_plugins():
    tree = ast.parse(open(os.path.join(CLASSIFIERS, 'seo_score', 'libs', 'indicators.py'), encoding='utf-8').read())
    assert 'identify_plugins' in {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}


def test_seo_score_gets_its_own_indicators_after_geo_score():
    """In one process: the geo libs folder first on sys.path and its indicators.py already imported."""
    for mod in ('seleniumbase', 'spacy', 'textstat', 'langdetect', 'bs4', 'lxml'):
        pytest.importorskip(mod)
    code = (
        "import sys, os\n"
        f"sys.path.insert(0, {os.path.join(CLASSIFIERS, 'geo_score', 'libs')!r})\n"
        "import indicators\n"
        "assert not hasattr(indicators, 'identify_plugins')\n"
        f"sys.path.insert(0, {os.path.join(CLASSIFIERS, 'seo_score')!r})\n"
        "import seo_score\n"
        "assert callable(seo_score.identify_plugins)\n"
        "print('ok')\n"
    )
    out = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr[-2000:]
    assert 'ok' in out.stdout


def _helper_class():
    if BACKEND not in sys.path:
        sys.path.insert(0, BACKEND)
    spec = importlib.util.spec_from_file_location(
        'classifier_lib_helper_env', os.path.join(BACKEND, 'classifier', 'libs', 'lib_helper.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.Helper


def test_storage_helper_uses_the_environment_variables(monkeypatch):
    Helper = _helper_class()
    cfg = json.dumps({'api-key': 'from-config', 'storage-url': 'https://storage.example.org/upload'})
    monkeypatch.setenv('RAT_STORAGE_API_KEY', 'local-key')
    monkeypatch.setenv('RAT_STORAGE_URL', 'http://127.0.0.1:5001/upload')
    with patch('builtins.open', mock_open(read_data=cfg)):
        h = Helper()
    assert h.api_key == 'local-key'
    assert h.base_url == 'http://127.0.0.1:5001'


def test_storage_helper_without_variables_uses_the_config(monkeypatch):
    Helper = _helper_class()
    cfg = json.dumps({'api-key': 'from-config', 'storage-url': 'https://storage.example.org/upload'})
    monkeypatch.delenv('RAT_STORAGE_API_KEY', raising=False)
    monkeypatch.delenv('RAT_STORAGE_URL', raising=False)
    with patch('builtins.open', mock_open(read_data=cfg)):
        h = Helper()
    assert h.api_key == 'from-config'
    assert h.base_url == 'https://storage.example.org'
