"""
Zugriffsschutz für Studien.

Eine Studie dürfen nur die eingetragenen Forschenden (study.users) und
Super-Admins sehen oder ändern. Diese Tests prüfen, dass ein anderes
eingeloggtes Konto überall 403 bekommt, ein Super-Admin überall durchkommt
und nicht eingeloggte Aufrufe auf den Login umgeleitet werden.
"""
from datetime import datetime

import pytest

from app import db

PASSWORD = 'Test1234!'


def _ensure_user(email, super_admin=False):
    from app.models import User
    from flask_security import hash_password
    user = User.query.filter_by(email=email).first()
    if user is None:
        user = User(
            email=email,
            password=hash_password(PASSWORD),
            active=True,
            confirmed_at=datetime.now(),
            fs_uniquifier=f'uniq-{email}',
            super_admin=super_admin,
        )
        db.session.add(user)
        db.session.commit()
    return user


def _login(app, email):
    c = app.test_client()
    r = c.post('/login', data={'email': email, 'password': PASSWORD}, follow_redirects=False)
    assert r.status_code == 302, f'Login fehlgeschlagen für {email}'
    return c


@pytest.fixture(scope='module')
def users(app):
    with app.app_context():
        _ensure_user('other@example.com')
        _ensure_user('super@example.com', super_admin=True)


@pytest.fixture
def other_client(app, users):
    return _login(app, 'other@example.com')


@pytest.fixture
def super_client(app, users):
    return _login(app, 'super@example.com')


@pytest.fixture
def query_id(app, study_id):
    from app.models import Query
    with app.app_context():
        q = Query(query='zugriffstest', study_id=study_id, created_at=datetime.now())
        db.session.add(q)
        db.session.commit()
        return q.id


@pytest.fixture
def serp_id(app, study_id):
    from app.models import Serp
    with app.app_context():
        s = Serp(study_id=study_id, page=1, file_path=None, created_at=datetime.now())
        db.session.add(s)
        db.session.commit()
        return s.id


# GET-Routen, die eine Studie über die URL ansprechen
STUDY_GET_ROUTES = [
    '/study/{sid}',
    '/study/{sid}/edit',
    '/study/{sid}/delete',
    '/study/{sid}/progress',
    '/study/{sid}/queries',
    '/study/{sid}/questions',
    '/study/{sid}/question/new',
    '/study/{sid}/questions/export',
    '/study/{sid}/questions/import',
    '/study/{sid}/question-set/main',
    '/study/{sid}/question-set/pre',
    '/study/{sid}/question-set/post/export',
    '/study/{sid}/filters',
    '/study/{sid}/participants',
    '/study/{sid}/preview/welcome',
    '/study/{sid}/preview/completed',
    '/study/{sid}/preview/assessment',
    '/study/{sid}/preview/survey/pre',
    '/{sid}/analysis',
    '/{sid}/export',
]


class TestOtherUserIsForbidden:
    @pytest.mark.parametrize('route', STUDY_GET_ROUTES)
    def test_get_routes(self, other_client, study_id, route):
        r = other_client.get(route.format(sid=study_id))
        assert r.status_code == 403, route

    @pytest.mark.parametrize('route', ['/study/{sid}/question-set/main', '/study/{sid}/question-set/pre/import'])
    def test_question_editor_posts(self, other_client, study_id, route):
        r = other_client.post(route.format(sid=study_id), json={'questions': [], 'data': []})
        assert r.status_code == 403, route

    def test_close_study_does_not_archive(self, other_client, app, study_id):
        from app.models import Study
        r = other_client.post(f'/study/{study_id}/close')
        assert r.status_code == 403
        with app.app_context():
            assert db.session.get(Study, study_id).status != 4

    def test_delete_study_post(self, other_client, app, study_id):
        from app.models import Study
        r = other_client.post(f'/study/{study_id}/delete', data={'submit': 'Confirm'})
        assert r.status_code == 403
        with app.app_context():
            assert db.session.get(Study, study_id) is not None

    def test_update_settings(self, other_client, study_id):
        r = other_client.post(f'/study/{study_id}/update_settings', data={})
        assert r.status_code == 403

    def test_rename_via_hidden_id_field(self, other_client, app, study_id):
        from app.models import Study
        r = other_client.post('/study/new/create/', data={'id': study_id, 'name': 'gekapert', 'description': ''})
        assert r.status_code == 403
        with app.app_context():
            assert db.session.get(Study, study_id).name != 'gekapert'

    def test_add_queries(self, other_client, study_id):
        r = other_client.post(f'/study/{study_id}/add_queries', data={'queries': 'x'})
        assert r.status_code == 403

    def test_delete_query(self, other_client, app, query_id):
        from app.models import Query
        r = other_client.post(f'/query/{query_id}/delete')
        assert r.status_code == 403
        with app.app_context():
            assert db.session.get(Query, query_id) is not None

    def test_question_detail_and_delete(self, other_client, question_id):
        assert other_client.get(f'/question/{question_id}').status_code == 403
        assert other_client.post(f'/question/{question_id}/delete', data={'submit': 'Confirm'}).status_code == 403

    def test_retry_classifier_errors(self, other_client, study_id):
        assert other_client.post(f'/{study_id}/retry_classifier_errors').status_code == 403

    def test_serp_image(self, other_client, serp_id):
        assert other_client.get(f'/serp_image/{serp_id}').status_code == 403

    def test_delete_participant(self, other_client, app, participant_id):
        from app.models import Participant
        r = other_client.post(f'/participant/{participant_id}/delete')
        assert r.status_code == 403
        with app.app_context():
            assert db.session.get(Participant, participant_id) is not None

    def test_llm_connection_cannot_use_stored_key_of_other_study(self, other_client, study_id):
        r = other_client.post('/study/test_llm_connection', json={
            'study_id': study_id, 'task_id': 't1', 'api_key': '',
            'base_url': 'http://127.0.0.1:9', 'model': 'x'})
        assert r.status_code == 403

    def test_studies_overview(self, other_client):
        assert other_client.get('/studies').status_code == 403


class TestSuperAdminHasAccess:
    @pytest.mark.parametrize('route', STUDY_GET_ROUTES)
    def test_get_routes(self, super_client, study_id, route):
        r = super_client.get(route.format(sid=study_id))
        assert r.status_code != 403 and r.status_code < 500, (route, r.status_code)

    def test_studies_overview(self, super_client):
        assert super_client.get('/studies').status_code == 200


class TestOwnerHasAccess:
    @pytest.mark.parametrize('route', STUDY_GET_ROUTES)
    def test_get_routes(self, auth_client, study_id, route):
        r = auth_client.get(route.format(sid=study_id))
        assert r.status_code != 403 and r.status_code < 500, (route, r.status_code)


class TestAnonymous:
    @pytest.mark.parametrize('route', STUDY_GET_ROUTES)
    def test_redirected_to_login(self, client, study_id, route):
        r = client.get(route.format(sid=study_id), follow_redirects=False)
        assert r.status_code == 302, route
        assert 'login' in r.location


class TestLlmConnection:
    def test_no_fallback_to_master_key(self, auth_client, app):
        app.config['LLM_SECRET_KEY'] = 'master-key-must-not-leave-the-server'
        r = auth_client.post('/study/test_llm_connection', json={
            'study_id': None, 'task_id': None, 'api_key': '',
            'base_url': 'http://127.0.0.1:9', 'model': 'x'})
        body = r.get_json()
        assert body['success'] is False
        assert 'No API key' in body['message']


class TestUnknownIds:
    def test_non_numeric_study_id_is_404(self, auth_client):
        assert auth_client.get('/study/abc').status_code == 404
