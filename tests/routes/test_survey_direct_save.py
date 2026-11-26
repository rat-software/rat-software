"""
Questionnaires (pre-/post-survey) are saved directly (endpoint kept; the page uses the shared editor) from their dialog (local test 2026-11-25: they were only kept
in a hidden field until "Save Study Configurations", and closing the dialog discarded changes without asking).
"""
import json
import os
import re
import shutil
import subprocess
import tempfile

import pytest

from app import db

QUESTIONS = [
    {'id': 'q_pre_1', 'title': 'How old are you?', 'type': 'short_text', 'mandatory': True},
    {'id': 'q_pre_2', 'title': 'Do you search daily?', 'type': 'single_choice', 'mandatory': False,
     'options': [{'value': '1', 'label': 'Yes'}, {'value': '2', 'label': 'No'}]},
]


def _post(client, study_id, kind, value):
    return client.post(f'/study/{study_id}/survey/{kind}', json={'survey': value})


def _stored(app, study_id):
    from app.models import Study
    with app.app_context():
        s = db.session.get(Study, study_id)
        return s.pre_survey_json, s.post_survey_json


def test_saves_and_removes_a_questionnaire(app, auth_client, study_id):
    r = _post(auth_client, study_id, 'pre', json.dumps(QUESTIONS))
    assert r.status_code == 200 and r.get_json() == {'ok': True, 'count': 2}
    pre, post = _stored(app, study_id)
    assert json.loads(pre)[1]['id'] == 'q_pre_2' and not post               # ids kept, only the pre-survey
    r = _post(auth_client, study_id, 'pre', '')
    assert r.get_json() == {'ok': True, 'count': 0}
    assert _stored(app, study_id)[0] == ''


@pytest.mark.parametrize('value, reason', [
    ('{not json', 'not valid JSON'),
    ('{"title": "x"}', 'must be a list'),
    ('[{"title": "", "type": "short_text"}]', 'has no text'),
    ('[{"title": "x", "type": "video"}]', 'unknown type'),
])
def test_rejects_invalid_questionnaires(app, auth_client, study_id, value, reason):
    before = _stored(app, study_id)
    r = _post(auth_client, study_id, 'post', value)
    assert r.status_code == 400 and reason in r.get_json()['error']
    assert _stored(app, study_id) == before


def test_unknown_kind(auth_client, study_id):
    assert _post(auth_client, study_id, 'middle', '').status_code == 404


def test_page_uses_the_shared_question_editor(auth_client, study_id):
    # since 2026-11-26 the surveys and the main questions share one dialog that saves at once
    html = auth_client.get(f'/study/{study_id}').get_data(as_text=True)
    assert f'/study/{study_id}/question-set/__kind__' in html and 'rat-question-editor.js' in html
    assert 'Save questions' in html and 'Apply (then save the study)' not in html
    for kind in ('main', 'pre', 'post'):
        assert f'data-rat-questions="{kind}"' in html and f'data-rat-question-count="{kind}"' in html
    assert 'pre_survey_hidden' not in html and 'surveyBuilderModal' not in html


def test_editor_script_asks_before_discarding():
    src = open(os.path.join(os.path.dirname(__file__), '..', '..', 'rat-frontend', 'app', 'static',
                            'rat-question-editor.js'), encoding='utf-8').read()
    assert "addEventListener('hide.bs.modal'" in src and 'Discard the changes to these questions?' in src


@pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')
def test_page_scripts_parse(auth_client, study_id):
    html = auth_client.get(f'/study/{study_id}').get_data(as_text=True)
    scripts = [s for s in re.findall(r'<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>', html, re.S) if s.strip()]
    assert scripts
    with tempfile.TemporaryDirectory() as tmp:
        for i, code in enumerate(scripts):
            path = os.path.join(tmp, f's{i}.js')
            with open(path, 'w', encoding='utf-8') as f:
                f.write(code)
            out = subprocess.run(['node', '--check', path], capture_output=True, text=True)
            assert out.returncode == 0, out.stderr[-1500:]
