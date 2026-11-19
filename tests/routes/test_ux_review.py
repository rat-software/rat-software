"""
Fixes from the UX review (rat-update-kit/UX-PRUEFUNG.md): joining only open studies, a hint for researchers
on their own invitation link, consent before a participant is stored, robust login with name and code,
clear end page, question validation, account e-mails, import summary, "save and continue", participant title.
"""
import io
import json
import zipfile
from datetime import datetime

import pytest

from app import db
from app.models import Answer, Participant, Question, QuestionType, Study, User

from .test_assignment import make_study, new_participant, work  # noqa: F401  (fixture and helpers)


def _own(app, sid):
    with app.app_context():
        from app.models import Result
        s = db.session.get(Study, sid)
        s.users.append(User.query.filter_by(email='admin@example.com').first())
        db.session.query(Result).filter_by(study_id=sid).update({'result_type_text': 'organic'})
        db.session.commit()


def _joined(app, sid):
    """Participants who joined via the link (named user<id>); removed by _drop_joined."""
    with app.app_context():
        return [p.id for p in db.session.get(Study, sid).participants if p.name.startswith('user')]


def _drop_joined(app, sid):
    with app.app_context():
        for p in list(db.session.get(Study, sid).participants):
            if p.name.startswith('user'):
                db.session.query(Answer).filter_by(participant_id=p.id).delete()
                p.studies.clear()
                db.session.delete(p)
        db.session.commit()


def _flashes(client):
    with client.session_transaction() as s:
        return [m for _, m in s.get('_flashes', [])]


# --- H7: only open studies take participants ----------------------------------------------------------

def test_study_without_questions_takes_nobody(app, client, make_study):
    sid = make_study(queries=1, results=1)
    with app.app_context():
        db.session.query(Question).filter_by(study_id=sid).delete()
        db.session.commit()
    page = client.get(f'/join/{sid}').get_data(as_text=True)
    assert 'This study is not open yet.' in page
    client.post(f'/join/{sid}', data={'new': 'y'})
    client.get(f'/join/{sid}?PROLIFIC_PID=abc&STUDY_ID=x&SESSION_ID=y')
    assert _joined(app, sid) == []
    with app.app_context():
        assert db.session.query(Participant).filter_by(external_id='abc').count() == 0


def test_study_without_result_types_takes_nobody(app, client, make_study):
    sid = make_study(queries=1, results=1, types='')
    assert 'This study is not open yet.' in client.get(f'/join/{sid}').get_data(as_text=True)


def test_study_whose_pages_are_not_saved_yet_takes_nobody(app, client, make_study):
    sid = make_study(queries=1, results=2, progress=lambda q, pos: 0)       # pages still waiting to be saved
    assert 'This study is not open yet.' in client.get(f'/join/{sid}').get_data(as_text=True)
    client.post(f'/join/{sid}', data={'new': 'y'})
    assert _joined(app, sid) == []


# --- H1: a researcher opening their own link is told first -----------------------------------------

def test_researcher_sees_a_hint_and_stays_signed_in(app, auth_client, make_study):
    sid = make_study(queries=1, results=1)
    _own(app, sid)
    page = auth_client.get(f'/join/{sid}').get_data(as_text=True)
    assert 'You are signed in as a researcher.' in page and f'/study/{sid}/pretest' in page
    assert auth_client.get(f'/study/{sid}').status_code == 200            # still signed in
    auth_client.post(f'/join/{sid}', data={'new': 'y'})                  # starting signs out
    assert auth_client.get(f'/study/{sid}').status_code == 302
    _drop_joined(app, sid)


# --- H5: consent before anything is stored -----------------------------------------------------------

def test_consent_before_the_participant_is_stored(app, client, make_study):
    sid = make_study(queries=1, results=1, consent_text='We keep your answers for 10 years.')
    page = client.post(f'/join/{sid}', data={'new': 'y'}).get_data(as_text=True)
    assert 'We keep your answers for 10 years.' in page and _joined(app, sid) == []
    declined = client.post(f'/join/{sid}', data={'consent': 'no'}).get_data(as_text=True)
    assert 'Nothing has been recorded' in declined and _joined(app, sid) == []
    r = client.post(f'/join/{sid}', data={'consent': 'yes'})
    assert r.status_code == 302 and '/participant/' in r.location
    [pid] = _joined(app, sid)
    with app.app_context():
        assert db.session.get(Participant, pid).consent_at is not None
    # straight on to the assessment: no second consent page
    page = client.get(f'/assessment/{pid}/{sid}').get_data(as_text=True)
    assert 'I agree and want to take part' not in page
    _drop_joined(app, sid)


def test_panel_link_asks_for_consent_first(app, client, make_study):
    sid = make_study(queries=1, results=1, consent_text='Consent text.')
    url = f'/join/{sid}?PROLIFIC_PID=p77&STUDY_ID=s&SESSION_ID=x'
    assert 'Consent text.' in client.get(url).get_data(as_text=True)
    with app.app_context():
        assert db.session.query(Participant).filter_by(external_id='p77').count() == 0
    r = client.post(url, data={'consent': 'yes'})
    assert r.status_code == 302 and '/assessment/' in r.location
    with app.app_context():
        p = db.session.query(Participant).filter_by(external_id='p77').one()
        assert p.consent_at is not None
        p.studies.clear()
        db.session.delete(p)
        db.session.commit()


# --- H8: login with name and code, as phones type it ----------------------------------------------------

def test_login_ignores_capitals_and_spaces(app, client, make_study):
    sid = make_study(queries=1, results=1)
    with app.app_context():
        p = new_participant(sid, 1)
        name, code = p.name, p.password
    page = client.get(f'/returning/{sid}').get_data(as_text=True)
    assert 'autocapitalize="none"' in page and 'inputmode="numeric"' in page and 'for example user12' in page
    r = client.post(f'/returning/{sid}', data={'username': ' ' + name.upper() + ' ', 'password': str(code)})
    assert r.status_code == 302 and '/assessments/' in r.location


# --- H3 / H9: end page ----------------------------------------------------------------------------------

def test_end_page_thanks_and_names_the_unit(app, client, make_study):
    sid = make_study(queries=2, results=1)
    with app.app_context():
        p = new_participant(sid, 1)
        work(sid, p)
        pid = p.id
    from app.utils import participant_session
    with client.session_transaction() as s:
        s[participant_session.SESSION_KEY] = [pid]
    page = client.get(f'/study/{sid}/assessments/{pid}').get_data(as_text=True)
    assert 'Thank you for taking part!' in page and 'search queries completed' in page
    assert 'You can close this page now.' in page and 'Welcome,' not in page


def test_nothing_to_assess_is_not_called_complete(app, client, make_study):
    sid = make_study(queries=1, results=1)
    with app.app_context():
        from app.models import Result
        db.session.query(Result).filter_by(study_id=sid).update({'url': None, 'normalized_url': None})
        p = new_participant(sid, 1)
        pid = p.id
        # nothing assessable: drop the results
        from app.models import ResultSource
        ids = [r.id for r in db.session.query(Result).filter_by(study_id=sid)]
        db.session.query(ResultSource).filter(ResultSource.result_id.in_(ids)).delete(synchronize_session=False)
        db.session.query(Result).filter_by(study_id=sid).delete()
        db.session.commit()
    from app.utils import participant_session
    with client.session_transaction() as s:
        s[participant_session.SESSION_KEY] = [pid]
    page = client.get(f'/study/{sid}/assessments/{pid}').get_data(as_text=True)
    assert 'There is nothing to assess at the moment.' in page
    assert 'Assessment Complete!' not in page


# --- participant pages: own title, slim footer, language attribute ------------------------------------

def test_participant_pages_use_the_title_and_a_slim_footer(app, client, auth_client, make_study):
    sid = make_study(queries=1, results=1, participant_language='de')
    _own(app, sid)
    auth_client.post(f'/study/{sid}/update_settings', data={'study_mode': 'human', 'sections_sent': 'design',
                                                             'participant_title': 'Suchmaschinen-Studie',
                                                             'assessment_result_types': 'organic'})
    with app.app_context():
        assert db.session.get(Study, sid).participant_title == 'Suchmaschinen-Studie'
    visitor = app.test_client()
    page = visitor.get(f'/join/{sid}').get_data(as_text=True)
    assert 'Suchmaschinen-Studie' in page and '<html lang="de">' in page
    assert 'Datenschutz' in page and 'Roadmap' not in page and 'github.com/rat-software' not in page


# --- H2: questions need a text and answer options -----------------------------------------------------

def test_new_question_is_checked(app, auth_client, make_study):
    sid = make_study(queries=1, results=1)
    _own(app, sid)
    r = auth_client.post(f'/study/{sid}/question/new', data={'q_type': 'likert_scale', 'text': '', 'position': 3,
                                                              'options-0-value': '1', 'options-0-label': 'low',
                                                              'options-1-value': '', 'options-1-label': ''})
    page = r.get_data(as_text=True)
    assert 'Please enter the question.' in page and 'Please give at least two answer options.' in page
    with app.app_context():
        assert db.session.query(Question).filter_by(study_id=sid).count() == 2       # only the two of make_study


# --- "save and continue" -----------------------------------------------------------------------------

def test_save_and_continue_goes_on_but_only_inside_rat(app, auth_client, make_study):
    sid = make_study(queries=1, results=1)
    _own(app, sid)
    base = {'study_mode': 'human', 'sections_sent': 'design', 'assessment_result_types': 'organic'}
    r = auth_client.post(f'/study/{sid}/update_settings', data=dict(base, next=f'/study/{sid}/question/new'))
    assert r.location.endswith(f'/study/{sid}/question/new')
    for bad in ('https://example.org/', '//example.org/x', '/\\example.org'):
        r = auth_client.post(f'/study/{sid}/update_settings', data=dict(base, next=bad))
        assert r.location.endswith(f'/study/{sid}'), bad


# --- H10: account e-mails --------------------------------------------------------------------------------

def test_account_mails_have_a_subject_and_the_same_text(app):
    from flask_security.utils import config_value

    class U:
        email = 'x@example.org'
    with app.test_request_context('/'):
        sec = app.extensions['security']
        assert config_value('EMAIL_SUBJECT_REGISTER').startswith('RAT:')
        assert config_value('EMAIL_SUBJECT_PASSWORD_RESET').startswith('RAT:')
        for t, extra in [('welcome', {'confirmation_link': 'https://r/c/T'}), ('reset_instructions', {'reset_link': 'https://r/r/T'})]:
            html = sec.render_template(f'security/email/{t}.html', user=U(), security=sec, **extra)
            txt = sec.render_template(f'security/email/{t}.txt', user=U(), security=sec, **extra)
            assert html.lstrip().startswith('<p>Hello,</p>')                     # no stray title line
            assert 'The RAT team' in txt and list(extra.values())[0] in txt


# --- import summary ---------------------------------------------------------------------------------------

def test_import_message_leaves_out_zero_counts(app, make_study, tmp_path):
    sid = make_study(queries=0, results=0)
    header = 'query,engine,country,lang,page,type,rank,title,url,snippet,image_url,ai_full_text,source_type\n'
    rows = ''.join(f'"q","Google","Germany","de",1,organic,{i},"T{i}","https://s.org/{i}","s",,,\n' for i in (1, 2))
    path = tmp_path / 'RAT_Export.zip'
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('rat_results.csv', '﻿' + header + rows)
    import app.views.study as sv
    with app.app_context():
        ok, message = sv.process_upload_file(sid, str(path))
    assert ok and message == 'Import complete: 2 organic results imported.'


# --- pages not saved because the result was uploaded too long ago ------------------------------------

def test_expired_pages_are_counted_and_explained(app, auth_client, make_study):
    sid = make_study(queries=1, results=3)
    _own(app, sid)
    with app.app_context():
        from app.models import Result, ResultSource
        ids = [r.id for r in db.session.query(Result).filter_by(study_id=sid)]
        db.session.query(ResultSource).filter(ResultSource.result_id.in_(ids[:2])).update(
            {'progress': -1, 'counter': 3, 'job_server': 'expired_14_days'}, synchronize_session=False)
        db.session.commit()
    data = auth_client.get(f'/study/{sid}/progress', headers={'X-Requested-With': 'fetch'}).get_json()
    assert data['failed_scrape_count'] == 2 and data['expired_count'] == 2
    page = auth_client.get(f'/study/{sid}').get_data(as_text=True)
    assert 'uploaded too long after the search to be saved' in page
