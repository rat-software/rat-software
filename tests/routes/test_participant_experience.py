"""
Block C: participant pages in German, consent before taking part, deleting a participant on request,
system status for super admins, hint when results come from an outdated extension.
"""
import io
import json
import zipfile
from datetime import datetime, timedelta

import pytest

from app import db
from app.models import Answer, LogEntry, Participant, Study, User
from app.utils import participant_session

from .test_assignment import make_study, new_participant, work  # noqa: F401  (fixture and helpers)


def _own(app, sid):
    with app.app_context():
        s = db.session.get(Study, sid)
        s.users.append(User.query.filter_by(email='admin@example.com').first())
        db.session.commit()


def _as_participant(client, pid):
    with client.session_transaction() as s:
        s[participant_session.SESSION_KEY] = [pid]


def _flashes(client):
    with client.session_transaction() as s:
        return [m for _, m in s.get('_flashes', [])]


# --- language -------------------------------------------------------------------------------------------

def test_translation_falls_back_to_english():
    from app.utils.i18n import tr
    assert tr('Submit', 'de') == 'Absenden'
    assert tr('Submit', 'en') == 'Submit'
    assert tr('A text nobody translated', 'de') == 'A text nobody translated'
    assert tr('Result {current} of {total}', 'de', current=2, total=5) == 'Ergebnis 2 von 5'


def test_german_participant_pages(app, client, make_study):
    sid = make_study(queries=1, results=2, group_by_query=False, live_link_mode=True, participant_language='de')
    join = client.get(f'/join/{sid}?rat_screen=1280').get_data(as_text=True)
    assert 'In dieser Studie bewerten Sie Suchergebnisse' in join and 'value="Studie starten"' in join
    login = client.get(f'/returning/{sid}?rat_screen=1280').get_data(as_text=True)
    assert 'Anmelden' in login and '>Name<' in login
    with app.app_context():
        pid = new_participant(sid, 1).id
    _as_participant(client, pid)
    page = client.get(f'/assessment/{pid}/{sid}', follow_redirects=True).get_data(as_text=True)
    assert 'Absenden' in page and 'Ergebnis 1 von 2' in page and 'Dieses Ergebnis überspringen' in page
    progress = client.get(f'/study/{sid}/assessments/{pid}').get_data(as_text=True)
    assert 'Ihr Fortschritt' in progress
    start = client.get(f'/participant/{pid}').get_data(as_text=True)
    assert 'Ihre Zugangsdaten' in start


def test_language_is_saved_and_copied(app, auth_client, make_study):
    sid = make_study(queries=1, results=1)
    _own(app, sid)
    auth_client.post(f'/study/{sid}/update_settings', data={'study_mode': 'human', 'sections_sent': 'design',
                                                             'participant_language': 'de', 'consent_text': 'Wir speichern ...'})
    with app.app_context():
        s = db.session.get(Study, sid)
        assert s.participant_language == 'de' and s.consent_text == 'Wir speichern ...'
        from app.utils.study_copy import copy_study
        new = copy_study(s, User.query.filter_by(email='admin@example.com').first(), 'copy')
        assert (new.participant_language, new.consent_text) == ('de', 'Wir speichern ...')
        new.users, new.searchengines, new.classifier, new.assessment_result_types = [], [], [], []
        for q in new.questions:
            db.session.delete(q)
        db.session.delete(new)
        db.session.commit()


# --- consent --------------------------------------------------------------------------------------------

def test_consent_comes_first(app, client, make_study):
    sid = make_study(queries=1, results=1, group_by_query=False, live_link_mode=True,
                     consent_text='We store your answers for 10 years.')
    with app.app_context():
        pid = new_participant(sid, 1).id
    _as_participant(client, pid)
    page = client.get(f'/assessment/{pid}/{sid}').get_data(as_text=True)
    assert 'We store your answers for 10 years.' in page and 'I agree and want to take part' in page
    declined = client.post(f'/assessment/{pid}/{sid}', data={'consent': 'no'}).get_data(as_text=True)
    assert 'Nothing has been recorded' in declined
    with app.app_context():
        assert db.session.get(Participant, pid).consent_at is None
        assert db.session.query(Answer).filter_by(participant_id=pid).count() == 0
    r = client.post(f'/assessment/{pid}/{sid}', data={'consent': 'yes'})
    assert r.status_code == 302
    with app.app_context():
        assert db.session.get(Participant, pid).consent_at is not None
    page = client.get(f'/assessment/{pid}/{sid}', follow_redirects=True).get_data(as_text=True)
    assert 'I agree and want to take part' not in page and 'Submit' in page


def test_pretest_shows_the_consent(app, auth_client, make_study):
    sid = make_study(queries=1, results=1, consent_text='Consent please.')
    _own(app, sid)
    assert '2. Consent' in auth_client.get(f'/study/{sid}/pretest').get_data(as_text=True)   # after the start page
    page = auth_client.get(f'/study/{sid}/pretest/2').get_data(as_text=True)
    assert 'Consent please.' in page


# --- deleting a participant -----------------------------------------------------------------------------

def test_delete_participant_on_request(app, auth_client, make_study):
    sid = make_study(queries=1, results=2, group_by_query=False)
    _own(app, sid)
    with app.app_context():
        p = new_participant(sid, 1)
        work(sid, p)
        pid = p.id
    page = auth_client.get(f'/study/{sid}/participants').get_data(as_text=True)
    assert f'/participant/{pid}/delete' in page and 'deletion request' in page
    r = auth_client.post(f'/participant/{pid}/delete', data={'study_id': sid})
    assert r.location.endswith(f'/study/{sid}/participants')
    assert 'and all of their answers and survey answers were deleted' in ' '.join(_flashes(auth_client))
    with app.app_context():
        assert db.session.get(Participant, pid) is None
        assert db.session.query(Answer).filter_by(participant_id=pid).count() == 0


# --- system status --------------------------------------------------------------------------------------

@pytest.fixture
def super_admin(app):
    with app.app_context():
        u = User.query.filter_by(email='admin@example.com').first()
        before = u.super_admin
        u.super_admin = True
        db.session.commit()
    yield
    with app.app_context():
        User.query.filter_by(email='admin@example.com').first().super_admin = before
        db.session.commit()


def test_system_status(app, auth_client, super_admin):
    now = datetime.utcnow()
    with app.app_context():
        db.session.add_all([
            LogEntry(logged_at=now - timedelta(minutes=2), level='INFO', component='sources', server='scraper-1', source='rat-backend', message='x'),
            LogEntry(logged_at=now - timedelta(minutes=3), level='ERROR', component='sources', server='scraper-1', source='rat-backend', message='boom'),
            LogEntry(logged_at=now - timedelta(hours=5), level='WARNING', component='classifier', server='gpu-2', source='rat-backend', message='slow'),
        ])
        db.session.commit()
    try:
        page = auth_client.get('/admin/status').get_data(as_text=True)
        assert 'scraper-1' in page and 'gpu-2' in page and '2 min ago' in page and '5 h ago' in page
        assert 'quiet' in page                                        # gpu-2: nothing for 5 hours
        assert 'Result pages to save' in page and 'E-mail:' in page
    finally:
        with app.app_context():
            db.session.query(LogEntry).delete()
            db.session.commit()


def test_system_status_only_for_super_admins(app, auth_client):
    assert auth_client.get('/admin/status').status_code == 403


# --- outdated extension ---------------------------------------------------------------------------------

def _zip(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        for name, data in files.items():
            z.writestr(name, data)
    buf.seek(0)
    return zipfile.ZipFile(buf)


def test_version_of_an_upload_and_the_hint(app, monkeypatch):
    from app.utils import extension
    monkeypatch.setattr(extension, 'extension_version', lambda: '2.3.0')
    assert extension.version_of_upload(_zip({'export_manifest.json': json.dumps({'extension_version': '2.3.0'})})) == '2.3.0'
    log = '[t] TASK START: "a" using Google | RAT extension v2.2.4\n[t] TASK START: "b" | RAT extension v2.2.10\n'
    assert extension.version_of_upload(_zip({'activity_log.txt': log})) == '2.2.10'
    assert extension.version_of_upload(_zip({'rat_results.csv': 'x'})) is None
    assert 'RAT offers version 2.3.0' in extension.outdated_hint('2.2.10')
    assert extension.outdated_hint('2.3.0') is None and extension.outdated_hint(None) is None


def test_extension_export_carries_its_version():
    import os
    panel = open(os.path.join(os.path.dirname(__file__), '..', '..', 'rat-extension', 'sidepanel.js'), encoding='utf-8').read()
    assert 'zip.file("export_manifest.json"' in panel and 'extension_version: chrome.runtime.getManifest().version' in panel


# --- more languages and own texts ----------------------------------------------------------------------

def test_every_template_language_is_complete_and_keeps_placeholders():
    import re
    from app.utils.i18n import CATALOGS, LANGUAGES, SOURCE_TEXTS
    assert set(CATALOGS) | {'en'} == set(LANGUAGES)
    for lang, catalog in CATALOGS.items():
        assert list(catalog) == SOURCE_TEXTS, lang
        for src, text in catalog.items():
            assert text.strip(), (lang, src)
            assert sorted(re.findall(r'\{\w+\}', src)) == sorted(re.findall(r'\{\w+\}', text)), (lang, src)


def test_own_texts_win_and_are_checked(app):
    from flask import g
    from app.utils.i18n import parse_texts, tr
    assert parse_texts('{"Submit": " Weiter! ", "Unknown text": "x", "Start": ""}') == {'Submit': 'Weiter!'}
    assert parse_texts('{"language": "de", "texts": {"Submit": "Los"}}') == {'Submit': 'Los'}   # exported file
    assert parse_texts('not json') == {} and parse_texts('[1, 2]') == {}
    with app.test_request_context('/'):
        g.rat_language, g.rat_texts = 'es', {'Submit': 'Mandar', 'Result {current} of {total}': 'Nº {current} / {totl}'}
        assert tr('Submit') == 'Mandar' and tr('Start') == 'Empezar'
        assert tr('Result {current} of {total}', current=1, total=4) == 'Resultado 1 de 4'   # broken placeholder: template text


def test_own_texts_on_the_participant_pages(app, client, auth_client, make_study):
    sid = make_study(queries=1, results=2, group_by_query=False, live_link_mode=True)
    _own(app, sid)
    with app.app_context():
        from app.models import Result
        db.session.query(Result).filter_by(study_id=sid).update({'result_type_text': 'organic'})
        db.session.commit()
    texts = json.dumps({'Submit': 'Enviar ahora', 'Start the study': 'Comenzar'})
    auth_client.post(f'/study/{sid}/update_settings', data={'study_mode': 'human', 'sections_sent': 'design',
                                                             'participant_language': 'es', 'participant_texts': texts,
                                                             'assessment_result_types': 'organic', 'live_link_mode': 'y'})
    with app.app_context():
        s = db.session.get(Study, sid)
        assert s.participant_language == 'es' and json.loads(s.participant_texts) == json.loads(texts)
        pid = new_participant(sid, 1).id
    visitor = app.test_client()                          # the researcher stays logged in on auth_client
    assert 'value="Comenzar"' in visitor.get(f'/join/{sid}?rat_screen=1280').get_data(as_text=True)
    _as_participant(visitor, pid)
    page = visitor.get(f'/assessment/{pid}/{sid}', follow_redirects=True).get_data(as_text=True)
    assert 'Enviar ahora' in page and 'Saltar este resultado' in page and 'Resultado 1 de 2' in page
    settings = auth_client.get(f'/study/{sid}').get_data(as_text=True)
    assert 'Edit participant texts' in settings and 'Español' in settings and '1 own text' not in settings
    # empty: back to the template
    auth_client.post(f'/study/{sid}/update_settings', data={'study_mode': 'human', 'sections_sent': 'design',
                                                             'participant_texts': '', 'assessment_result_types': 'organic', 'live_link_mode': 'y'})
    with app.app_context():
        assert db.session.get(Study, sid).participant_texts is None
