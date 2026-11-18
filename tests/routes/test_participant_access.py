"""
Participant pages are only open to the participant's own browser session
(rat-frontend/app/utils/participant_session.py), and wrong codes lock the login.
"""
from datetime import datetime

import pytest

from app import db


@pytest.fixture(autouse=True)
def no_old_failures(app):
    from app.models import ParticipantLoginFailure
    with app.app_context():
        ParticipantLoginFailure.query.delete()
        db.session.commit()
    yield
    with app.app_context():
        ParticipantLoginFailure.query.delete()
        db.session.commit()


@pytest.fixture
def two_participants(app, study_id):
    from app.models import Participant, Study
    with app.app_context():
        study = db.session.get(Study, study_id)
        ps = [Participant(name=f'access_p{i}', password=1000 + i, created_at=datetime.now()) for i in (1, 2)]
        for p in ps:
            p.studies.append(study)
        db.session.add_all(ps)
        db.session.commit()
        ids = [p.id for p in ps]
    yield ids
    with app.app_context():
        for pid in ids:
            p = db.session.get(Participant, pid)
            if p:
                p.studies.clear()          # SQLite in the tests does not cascade the link rows
                db.session.delete(p)
        db.session.commit()


def pages(study_id, pid):
    return [f'/participant/{pid}', f'/study/{study_id}/assessments/{pid}', f'/assessment/{pid}/{study_id}',
            f'/study/{study_id}/survey/pre/{pid}']


@pytest.mark.usefixtures("open_studies")
class TestSession:
    def test_without_login_participant_pages_send_to_the_code_login(self, client, study_id, two_participants):
        for url in pages(study_id, two_participants[0]):
            r = client.get(url, follow_redirects=False)
            assert r.status_code == 302, url
            assert f'/returning/{study_id}' in r.location or f'/participant/returning' in r.location, url

    def test_one_participant_cannot_open_the_pages_of_another(self, client, study_id, two_participants):
        p1, p2 = two_participants
        assert client.get(f'/resume/{p1}/1001').status_code == 302
        assert client.get(f'/participant/{p1}').status_code == 200
        for url in pages(study_id, p2):
            assert client.get(url, follow_redirects=False).status_code == 302, url
        # posting an answer for someone else does not reach the view either
        assert client.post(f'/assessment/{p2}/{study_id}', data={}, follow_redirects=False).status_code == 302

    def test_join_and_login_remember_the_participant(self, client, app, study_id, two_participants):
        r = client.post(f'/join/{study_id}', data={'new': 'y'}, follow_redirects=False)
        new_page = r.location
        assert client.get(new_page).status_code == 200
        r = client.post(f'/returning/{study_id}', data={'username': 'access_p2', 'password': '1002'})
        assert r.status_code == 302
        assert client.get(f'/participant/{two_participants[1]}').status_code == 200
        assert client.get(new_page).status_code == 200          # both remembered in this browser
        from app.models import Participant
        with app.app_context():
            joined = db.session.get(Participant, int(new_page.rstrip('/').rsplit('/', 1)[1]))
            joined.studies.clear()
            db.session.delete(joined)
            db.session.commit()

    def test_study_of_another_participant_is_not_found(self, client, app, two_participants):
        from app.models import Study
        with app.app_context():
            other = Study(name='Other study', status=0, created_at=datetime.now(), live_link_mode=True, visible=True)
            db.session.add(other)
            db.session.commit()
            other_id = other.id
        client.get(f'/resume/{two_participants[0]}/1001')
        assert client.get(f'/assessment/{two_participants[0]}/{other_id}').status_code == 404
        with app.app_context():
            db.session.delete(db.session.get(Study, other_id))
            db.session.commit()


class TestCodeLogin:
    def test_unknown_name_and_wrong_code_give_the_same_message(self, client, study_id, two_participants):
        a = client.post(f'/returning/{study_id}', data={'username': 'nobody', 'password': '1234'}).data
        b = client.post(f'/returning/{study_id}', data={'username': 'access_p1', 'password': '9999'}).data
        assert b'User name or code is incorrect.' in a and b'User name or code is incorrect.' in b

    def test_name_is_locked_after_ten_wrong_codes(self, client, study_id, two_participants):
        for code in range(2000, 2010):
            client.post(f'/returning/{study_id}', data={'username': 'access_p1', 'password': str(code)})
        r = client.post(f'/returning/{study_id}', data={'username': 'access_p1', 'password': '1001'})
        assert r.status_code == 200 and b'Too many wrong codes' in r.data
        r = client.get(f'/resume/{two_participants[0]}/1001', follow_redirects=True)
        assert b'Too many wrong codes' in r.data
        # the other participant is not affected
        assert client.post(f'/returning/{study_id}', data={'username': 'access_p2', 'password': '1002'}).status_code == 302

    def test_ip_is_blocked_after_fifty_wrong_codes(self, client, app, study_id, two_participants):
        from app.models import ParticipantLoginFailure
        with app.app_context():
            db.session.add_all([ParticipantLoginFailure(ip='127.0.0.1', created_at=datetime.utcnow()) for _ in range(50)])
            db.session.commit()
        r = client.post(f'/returning/{study_id}', data={'username': 'access_p2', 'password': '1002'})
        assert b'Too many wrong codes' in r.data
        other_ip = client.post(f'/returning/{study_id}', data={'username': 'access_p2', 'password': '1002'},
                               environ_base={'REMOTE_ADDR': '127.0.0.1'}, headers={'X-Real-IP': '203.0.113.9'})
        assert other_ip.status_code == 302

    def test_forwarded_ip_only_trusted_from_the_local_proxy(self, app):
        from app.utils.participant_session import client_ip
        with app.test_request_context(environ_base={'REMOTE_ADDR': '127.0.0.1'}, headers={'X-Real-IP': '203.0.113.9'}):
            assert client_ip() == '203.0.113.9'
        with app.test_request_context(environ_base={'REMOTE_ADDR': '198.51.100.7'}, headers={'X-Real-IP': '203.0.113.9'}):
            assert client_ip() == '198.51.100.7'
