"""
API keys of LLM tasks (app/utils/llm_keys.py, views/study.py update_settings and test_llm_connection).

Bug before 2026-12-11 (seen on the live server): a new LLM task with its key typed in, edited a second time
before the study was saved ("Leave blank to keep existing"), got the placeholder PLACEHOLDER_EXISTING_KEY
instead of its key; saving the study then encrypted and stored the placeholder as the key, and the provider
answered "invalid or expired" although the researcher never changed the key. The placeholder is never stored
now, the connection test says what is wrong with a stored key, and check-setup finds the damaged tasks.
"""
import json
from unittest.mock import MagicMock, patch

import pytest

from app import cli, db
from app.models import Classifier, Study
from app.utils import llm_keys
from app.utils.security import encrypt_key

SECRET = {'LLM_SECRET_KEY': 'test-master-key'}


@pytest.fixture
def secret(app):
    with patch.dict(app.config, SECRET):
        yield


def task(**kw):
    return {'id': 'llm_a', 'display_name': 'Stance', 'base_url': 'https://openrouter.ai/api/v1', 'model': 'm',
            'prompt': 'p', **kw}


# --- merge_task_keys / key_state --------------------------------------------------------------------

def test_the_placeholder_of_a_new_task_is_never_stored(app, secret):
    with app.app_context():
        tasks = [task(api_key=llm_keys.PLACEHOLDER)]
        missing, failed = llm_keys.merge_task_keys(tasks, old_tasks=[])
    assert tasks[0]['api_key'] == '' and missing == ['Stance'] and not failed


def test_a_stored_key_is_kept(app, secret):
    with app.app_context():
        stored = encrypt_key('sk-or-real')
        for sent in (llm_keys.PLACEHOLDER, '', None):
            tasks = [task(api_key=sent)]
            assert llm_keys.merge_task_keys(tasks, [task(api_key=stored)]) == ([], False)
            assert tasks[0]['api_key'] == stored


def test_a_new_key_is_encrypted(app, secret):
    with app.app_context():
        tasks = [task(api_key='sk-or-new')]
        llm_keys.merge_task_keys(tasks, [task(api_key=encrypt_key('sk-or-old'))])
        assert tasks[0]['api_key'].startswith('gAAAAA')
        assert llm_keys.key_state(tasks[0]['api_key']) == ('ok', 'sk-or-new')


def test_a_damaged_stored_key_is_not_kept(app, secret):
    with app.app_context():
        tasks = [task(api_key=llm_keys.PLACEHOLDER)]
        missing, _ = llm_keys.merge_task_keys(tasks, [task(api_key=encrypt_key(llm_keys.PLACEHOLDER))])
    assert tasks[0]['api_key'] == '' and missing == ['Stance']


def test_local_models_need_no_key(app, secret):
    with app.app_context():
        tasks = [task(api_key='', base_url='http://localhost:11434/v1'), task(id='b', api_key='', base_url='mlx://local')]
        assert llm_keys.merge_task_keys(tasks, []) == ([], False)


def test_without_llm_secret_key_nothing_is_stored_in_plain_text(app):
    with app.app_context(), patch.dict(app.config, {'LLM_SECRET_KEY': ''}), patch.dict('os.environ', {'LLM_SECRET_KEY': ''}):
        tasks = [task(api_key='sk-or-new')]
        missing, failed = llm_keys.merge_task_keys(tasks, [])
    assert failed and tasks[0]['api_key'] == ''


def test_key_states(app, secret):
    with app.app_context():
        assert llm_keys.key_state(encrypt_key('sk-1')) == ('ok', 'sk-1')
        assert llm_keys.key_state('sk-plain-old') == ('ok', 'sk-plain-old')       # stored before encryption
        assert llm_keys.key_state('') == ('missing', None)
        assert llm_keys.key_state(encrypt_key(llm_keys.PLACEHOLDER)) == ('broken', None)
        other = encrypt_key('sk-1')
    with app.app_context(), patch.dict(app.config, {'LLM_SECRET_KEY': 'another-master-key'}):
        assert llm_keys.key_state(other) == ('undecryptable', None)


# --- saving the study settings ----------------------------------------------------------------------

@pytest.fixture
def llm_study(app, auth_client, study_id):
    with app.app_context():
        clf = Classifier.query.filter_by(name='universal_llm').first()
        if clf is None:
            clf = Classifier(name='universal_llm', display_name='Universal LLM')
            db.session.add(clf)
            db.session.commit()
    return study_id


def _save(client, sid, tasks):
    with patch.dict(client.application.config, SECRET):
        return client.post(f'/study/{sid}/update_settings', data={
            'study_mode': 'hybrid', 'sections_sent': ['design', 'classifiers'],
            'llm_classifiers_json': json.dumps(tasks)})


def _flashes(client):
    with client.session_transaction() as s:
        return ' '.join(m for _, m in s.get('_flashes', []))


def test_saving_a_task_without_key_warns(app, auth_client, llm_study):
    _save(auth_client, llm_study, [task(api_key=llm_keys.PLACEHOLDER)])
    assert 'No API key is stored for the LLM task(s) "Stance"' in _flashes(auth_client)
    with app.app_context():
        assert json.loads(db.session.get(Study, llm_study).llm_classifiers_json)[0]['api_key'] == ''


def test_editing_a_saved_task_keeps_its_key(app, auth_client, llm_study):
    _save(auth_client, llm_study, [task(api_key='sk-or-real')])
    with app.app_context():
        stored = json.loads(db.session.get(Study, llm_study).llm_classifiers_json)[0]['api_key']
    _save(auth_client, llm_study, [task(api_key=llm_keys.PLACEHOLDER, prompt='changed')])
    with app.app_context(), patch.dict(app.config, SECRET):
        saved = json.loads(db.session.get(Study, llm_study).llm_classifiers_json)[0]
        assert saved['prompt'] == 'changed' and saved['api_key'] == stored
        assert llm_keys.key_state(saved['api_key']) == ('ok', 'sk-or-real')


# --- connection test --------------------------------------------------------------------------------

def _test_connection(client, sid, task_id='llm_a', api_key=''):
    return client.post('/study/test_llm_connection', json={
        'study_id': sid, 'task_id': task_id, 'api_key': api_key,
        'base_url': 'https://openrouter.ai/api/v1', 'model': 'm'}).get_json()


def _store(app, sid, api_key):
    with app.app_context():
        db.session.get(Study, sid).llm_classifiers_json = json.dumps([task(api_key=api_key)])
        db.session.commit()


def test_connection_with_the_stored_key(app, auth_client, llm_study, secret):
    with app.app_context():
        _store(app, llm_study, encrypt_key('sk-or-real'))
    openai = MagicMock()
    with patch.dict('sys.modules', {'openai': MagicMock(OpenAI=openai)}):
        assert _test_connection(auth_client, llm_study)['success']
    assert openai.call_args.kwargs['api_key'] == 'sk-or-real'


@pytest.mark.parametrize('stored, says', [
    ('placeholder', 'not a key (an error of an older RAT version'),
    ('', 'No API key is stored for this task'),
    ('other-master', 'LLM_SECRET_KEY of this server differs'),
])
def test_connection_explains_an_unusable_stored_key(app, auth_client, llm_study, secret, stored, says):
    with app.app_context():
        if stored == 'placeholder':
            stored = encrypt_key(llm_keys.PLACEHOLDER)
        elif stored == 'other-master':
            with patch.dict(app.config, {'LLM_SECRET_KEY': 'another-master-key'}):
                stored = encrypt_key('sk-1')
    _store(app, llm_study, stored)
    openai = MagicMock()
    with patch.dict('sys.modules', {'openai': MagicMock(OpenAI=openai)}):
        body = _test_connection(auth_client, llm_study)
    assert body['success'] is False and says in body['message']
    openai.assert_not_called()                     # nothing is sent to the provider


def test_connection_of_an_unsaved_task_asks_for_the_key(app, auth_client, llm_study, secret):
    body = _test_connection(auth_client, llm_study, task_id='llm_new')
    assert body['success'] is False and 'not saved yet' in body['message']


# --- check-setup ------------------------------------------------------------------------------------

def test_check_setup_names_studies_with_unusable_keys(app, llm_study, secret):
    with app.app_context():
        assert cli._llm_key_check()[0] == 'ok'
        _store(app, llm_study, encrypt_key(llm_keys.PLACEHOLDER))
        status, topic, message = cli._llm_key_check()
    assert (status, topic) == ('warn', 'llm keys') and f'study {llm_study}' in message
