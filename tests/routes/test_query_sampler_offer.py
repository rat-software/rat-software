"""
The query sampler is offered only where it works (app/utils/services.py): every backend reports whether it has
Google Ads access (table service_status, rat-backend/query_sampler/db.py). Another institution's RAT without
that access does not show the menu entry, the dashboard card, the hints and the assistant's answer
"I need search queries first", and /query_sampler/new explains it instead of a form whose studies would wait
forever. QUERY_SAMPLER=on|off overrides it (the other route tests run with "on", see conftest.py).
"""
import json
from datetime import datetime, timedelta
from unittest.mock import patch

import pytest

from app import cli, db
from app.models import ServiceStatus


@pytest.fixture
def auto(app):
    with patch.dict(app.config, {'QUERY_SAMPLER': 'auto'}):
        yield


def report(app, ok, server='backend-1', age=timedelta(minutes=3), detail=None):
    with app.app_context():
        db.session.merge(ServiceStatus(service='query_sampler', server=server, ok=ok,
                                       detail=detail or ('Google Ads access is set up' if ok else 'missing: X'),
                                       updated_at=datetime.utcnow() - age))
        db.session.commit()


@pytest.fixture(autouse=True)
def clean(app):
    yield
    with app.app_context():
        ServiceStatus.query.delete()
        db.session.commit()


@pytest.fixture
def super_admin(app):
    """The admin of the test database as super admin: only super admins see why the query sampler is missing."""
    from app.models import User
    with app.app_context():
        user = User.query.filter_by(email='admin@example.com').first()
        before, user.super_admin = user.super_admin, True
        db.session.commit()
    yield
    with app.app_context():
        User.query.filter_by(email='admin@example.com').first().super_admin = before
        db.session.commit()


def offered(client):
    page = client.get('/dashboard').get_data(as_text=True)
    return 'New Query Sampler' in page, 'id="query-sampler-studies"' in page


def test_nothing_reported_nothing_offered(app, auth_client, auto, super_admin):
    assert offered(auth_client) == (False, False)
    r = auth_client.get('/query_sampler/new')
    assert r.status_code == 503
    page = r.get_data(as_text=True)
    assert 'not available on this RAT' in page and 'no backend has reported yet' in page


def test_a_ready_backend_offers_it(app, auth_client, auto):
    report(app, True)
    assert offered(auth_client) == (True, True)
    assert auth_client.get('/query_sampler/new').status_code == 200


def test_one_ready_backend_is_enough(app, auth_client, auto):
    report(app, False, server='backend-1')
    report(app, True, server='backend-2')
    assert offered(auth_client)[0]


def test_a_backend_without_access_says_what_is_missing(app, auth_client, auto, super_admin):
    report(app, False, detail='Google Ads credentials are missing: GOOGLE_ADS_REFRESH_TOKEN')
    assert offered(auth_client) == (False, False)
    page = auth_client.get('/query_sampler/new').get_data(as_text=True)
    assert 'backend-1: Google Ads credentials are missing: GOOGLE_ADS_REFRESH_TOKEN' in page


def test_an_old_report_does_not_count(app, auth_client, auto, super_admin):
    report(app, True, age=timedelta(hours=2))          # backend stopped
    assert offered(auth_client) == (False, False)
    assert 'no backend has reported in the last hour' in auth_client.get('/query_sampler/new').get_data(as_text=True)


def test_researchers_see_no_setup_details(app, auth_client, auto):
    report(app, False, detail='Google Ads credentials are missing: GOOGLE_ADS_REFRESH_TOKEN')
    page = auth_client.get('/query_sampler/new').get_data(as_text=True)
    assert 'not available on this RAT' in page
    assert 'GOOGLE_ADS_REFRESH_TOKEN' not in page and 'qsSetupHint' not in page


def test_creating_is_refused_too(app, auth_client, auto):
    r = auth_client.post('/query_sampler/new/create', data={'data': json.dumps({'name': 'x'})})
    assert r.status_code == 503


def test_own_query_sampler_studies_stay_visible(app, auth_client, auto):
    from app.models import Qs_Study, User
    with app.app_context():
        user = User.query.filter_by(email='admin@example.com').first()
        study = Qs_Study(name='Old QS study', visible=True, created_at=datetime.utcnow())
        study.users.append(user)
        db.session.add(study)
        db.session.commit()
        sid = study.id
    try:
        page = auth_client.get('/dashboard').get_data(as_text=True)
        assert 'Old QS study' in page and 'New QS study' not in page
    finally:
        with app.app_context():
            db.session.delete(db.session.get(Qs_Study, sid))
            db.session.commit()


def test_the_assistant_leaves_out_the_query_sampler(app, auth_client, auto):
    page = auth_client.get('/study/new?start=assistant').get_data(as_text=True)
    assert 'Last question: where do your search results come from?' in page
    assert 'I need search queries first' not in page
    report(app, True)
    assert 'I need search queries first' in auth_client.get('/study/new?start=assistant').get_data(as_text=True)


@pytest.mark.parametrize('mode, expected', [('on', True), ('off', False)])
def test_the_setting_overrides_the_reports(app, auth_client, mode, expected):
    report(app, not expected)
    with patch.dict(app.config, {'QUERY_SAMPLER': mode}):
        assert offered(auth_client)[0] is expected


def test_check_setup_names_the_state(app, auto):
    report(app, True)
    with app.app_context(), app.test_request_context():
        from app.utils.services import query_sampler_state
        assert query_sampler_state() == (True, 'ready on backend-1')
    with patch.object(cli, '_operator_check', return_value=('ok', 'operator', '')):
        result = app.test_cli_runner().invoke(args=['check-setup'])
    assert 'query sampler' in result.output and 'offered: ready on backend-1' in result.output
