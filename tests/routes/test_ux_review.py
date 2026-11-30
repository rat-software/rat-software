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
    page = client.get(f'/join/{sid}?rat_screen=1280').get_data(as_text=True)
    assert 'This study is not open yet.' in page
    client.post(f'/join/{sid}', data={'new': 'y'})
    client.get(f'/join/{sid}?rat_screen=1280&PROLIFIC_PID=abc&STUDY_ID=x&SESSION_ID=y')
    assert _joined(app, sid) == []
    with app.app_context():
        assert db.session.query(Participant).filter_by(external_id='abc').count() == 0


def test_study_without_result_types_takes_nobody(app, client, make_study):
    sid = make_study(queries=1, results=1, types='')
    assert 'This study is not open yet.' in client.get(f'/join/{sid}?rat_screen=1280').get_data(as_text=True)


def test_study_whose_pages_are_not_saved_yet_takes_nobody(app, client, make_study):
    sid = make_study(queries=1, results=2, progress=lambda q, pos: 0)       # pages still waiting to be saved
    assert 'This study is not open yet.' in client.get(f'/join/{sid}?rat_screen=1280').get_data(as_text=True)
    client.post(f'/join/{sid}', data={'new': 'y'})
    assert _joined(app, sid) == []


# --- H1: a researcher opening their own link is told first -----------------------------------------

def test_researcher_sees_a_hint_and_stays_signed_in(app, auth_client, make_study):
    sid = make_study(queries=1, results=1)
    _own(app, sid)
    page = auth_client.get(f'/join/{sid}?rat_screen=1280').get_data(as_text=True)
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
    url = f'/join/{sid}?rat_screen=1280&PROLIFIC_PID=p77&STUDY_ID=s&SESSION_ID=x'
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
    page = client.get(f'/returning/{sid}?rat_screen=1280').get_data(as_text=True)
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
    page = visitor.get(f'/join/{sid}?rat_screen=1280').get_data(as_text=True)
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


# --- decisions of 2026-11-19 ------------------------------------------------------------------------------

def _remember(client, pid):
    from app.utils import participant_session
    with client.session_transaction() as s:
        s[participant_session.SESSION_KEY] = [pid]


def test_survey_slider_must_be_moved(app, client, make_study):
    survey = json.dumps([{'id': 'q_pre_a', 'title': 'How often do you search?', 'type': 'scale_number',
                          'mandatory': True, 'min': '1', 'max': '7', 'step': '1'}])
    sid = make_study(queries=1, results=1, pre_survey_json=survey)
    with app.app_context():
        pid = new_participant(sid, 1).id
    _remember(client, pid)
    page = client.get(f'/study/{sid}/survey/pre/{pid}').get_data(as_text=True)
    assert 'rat-slider-untouched' in page and 'name="q_pre_a" value=""' in page
    r = client.post(f'/study/{sid}/survey/pre/{pid}', data={'q_pre_a': ''})
    assert r.status_code == 200                                         # back to the survey: not answered
    with app.app_context():
        assert not db.session.get(Participant, pid).pre_survey_answers
    r = client.post(f'/study/{sid}/survey/pre/{pid}', data={'q_pre_a': '5'})
    assert r.status_code == 302
    with app.app_context():
        assert json.loads(db.session.get(Participant, pid).pre_survey_answers)[str(sid)] == {'q_pre_a': '5'}


def test_name_and_code_work_only_in_their_study(app, client, make_study):
    sid_a = make_study(queries=1, results=1)
    sid_b = make_study(queries=1, results=1)
    with app.app_context():
        p = new_participant(sid_a, 1)
        name, code, pid = p.name, p.password, p.id
    r = client.post(f'/returning/{sid_b}', data={'username': name, 'password': str(code)})
    assert r.status_code == 200 and 'User name or code is incorrect.' in r.get_data(as_text=True)
    with app.app_context():
        assert [s.id for s in db.session.get(Participant, pid).studies] == [sid_a]
    r = client.post(f'/returning/{sid_a}', data={'username': name, 'password': str(code)})
    assert r.status_code == 302


def test_edit_question_before_and_after_answers(app, auth_client, make_study):
    from app.models import Option
    sid = make_study(queries=1, results=2, group_by_query=False)
    _own(app, sid)
    with app.app_context():
        q = db.session.query(Question).filter_by(study_id=sid, position=1).first()
        qid = q.id
        db.session.add_all([Option(question_id=qid, value='1', label='yes', position=1),
                            Option(question_id=qid, value='0', label='no', position=2)])
        db.session.commit()
    # no answers yet: options can be replaced
    r = auth_client.post(f'/question/{qid}/edit', data={'title': 'Relevant?', 'position': 1,
                                                         'new-value-0': '2', 'new-label-0': 'very',
                                                         'new-value-1': '1', 'new-label-1': 'a bit',
                                                         'new-value-2': '0', 'new-label-2': 'not'})
    assert r.status_code == 302
    with app.app_context():
        opts = sorted((o.value, o.label) for o in db.session.get(Question, qid).options)
        assert opts == [('0', 'not'), ('1', 'a bit'), ('2', 'very')]
        assert db.session.get(Question, qid).title == 'Relevant?'
        p = new_participant(sid, 1)
        work(sid, p)                                              # answers given
        opt_ids = {o.value: o.id for o in db.session.get(Question, qid).options}
    page = auth_client.get(f'/question/{qid}/edit').get_data(as_text=True)
    assert 'answer(s) already given' in page and 'Value (fixed)' in page
    # values and the number of options stay; labels and wording can change
    data = {'title': 'How relevant?', 'position': 1, 'new-value-0': '9', 'new-label-0': 'x'}
    data.update({f'label-{i}': f'L{v}' for v, i in opt_ids.items()})
    auth_client.post(f'/question/{qid}/edit', data=data)
    with app.app_context():
        q = db.session.get(Question, qid)
        assert q.title == 'How relevant?'
        assert sorted((o.value, o.label) for o in q.options) == [('0', 'L0'), ('1', 'L1'), ('2', 'L2')]


# --- distribution, invitation, own data, needed pages (2026-11-19) ------------------------------------

def _assign_all(app, sid, n):
    """n participants, each gets their first query; returns the sets of result ids they got."""
    from app.utils import assignment
    from app.models import Answer
    sets = []
    with app.app_context():
        study = db.session.get(Study, sid)
        for i in range(n):
            p = new_participant(sid, 100 + i)
            assignment.assign_next(study, p)
            ids = {a.result_id for a in db.session.query(Answer).filter_by(participant_id=p.id) if a.result_id}
            sets.append(ids)
    return sets


def test_results_per_query_spread_over_participants(app, make_study):
    sid = make_study(queries=1, results=6, max_items_per_query=2, ratings_per_item=1)
    a, b, c, d = _assign_all(app, sid, 4)
    assert len(a) == len(b) == len(c) == 2
    assert a.isdisjoint(b) and a.isdisjoint(c) and b.isdisjoint(c)     # every result once
    assert d == set()                                                   # target reached everywhere


def test_result_types_take_turns_within_a_query(app, make_study):
    from app.utils import assignment
    from app.models import Answer
    sid = make_study(queries=1, results=3, ai=True, types='organic,ai_overview', max_items_per_query=2)
    with app.app_context():
        p = new_participant(sid, 1)
        assignment.assign_next(db.session.get(Study, sid), p)
        answers = db.session.query(Answer).filter_by(participant_id=p.id).all()
        assert {bool(a.result_id) for a in answers} == {True, False}    # one organic result and the AI overview


def test_invitation_waits_until_every_needed_page_is_done(app, make_study):
    from app.utils import assignment
    from app.models import Result, ResultSource
    sid = make_study(queries=1, results=3, progress=lambda q, pos: 1 if pos == 1 else 0)
    with app.app_context():
        study = db.session.get(Study, sid)
        assert not assignment.open_for_participants(study)              # 1 of 3 saved
        ids = [r.id for r in db.session.query(Result).filter_by(study_id=sid)]
        db.session.query(ResultSource).filter(ResultSource.result_id.in_(ids), ResultSource.progress == 0).update(
            {'progress': -1, 'counter': 3}, synchronize_session=False)  # the rest given up for good
        db.session.commit()
        assert assignment.open_for_participants(study)


def test_invite_or_recapture_choice_is_shown(app, auth_client, make_study):
    from app.models import Result, ResultSource
    sid = make_study(queries=1, results=3, study_mode='human')
    _own(app, sid)
    with app.app_context():
        ids = [r.id for r in db.session.query(Result).filter_by(study_id=sid)]
        db.session.query(ResultSource).filter(ResultSource.result_id == ids[0]).update(
            {'progress': -1, 'counter': 3}, synchronize_session=False)
        db.session.commit()
    page = auth_client.get(f'/study/{sid}').get_data(as_text=True)
    # the count sits in its own element (the progress polling updates it); the box is visible at once here
    assert '<span id="invite-choice-failed">1</span> of 3 result pages could not be saved' in page
    assert 'Recapture pages' in page
    box = page[page.index('id="invite-choice"') - 80:page.index('id="invite-choice"')]
    assert 'd-none' not in box


def test_only_needed_pages_count(app, make_study):
    from app.utils.collection import collection_progress, needed_page_types
    sid = make_study(queries=1, results=3, ai=True, types='ai_overview', progress=lambda q, pos: 0)
    with app.app_context():
        study = db.session.get(Study, sid)
        assert needed_page_types(study) == set()                         # AI Overviews need no saved page
        c = collection_progress(sid)
        assert c['pages_total'] == 0                                     # organic pages are not waited for
        from app.utils import assignment
        assert assignment.open_for_participants(study)


def test_csv_upload_is_marked_as_own_data(app, make_study, tmp_path):
    from app.models import Result
    import app.views.study as sv
    sid = make_study(queries=0, results=0)
    path = tmp_path / 'own.csv'
    path.write_text('query,engine,country,lang,page,type,rank,title,url,snippet,image_url,ai_full_text,source_type\n'
                    '"q","own","de","de",1,organic,1,"T","https://own.example/1","s",,,\n', encoding='utf-8')
    with app.app_context():
        ok, _ = sv.process_upload_file(sid, str(path))
        assert ok
        assert db.session.query(Result).filter_by(study_id=sid).one().engine_text == 'own_de_de (own data)'
        from app.utils.methods_record import methods_markdown
        assert 'Own data: 1 item(s)' in methods_markdown(db.session.get(Study, sid))


def test_collection_settings_reach_the_methods_record(app, make_study, tmp_path):
    import zipfile as _zip
    import app.views.study as sv
    sid = make_study(queries=0, results=0)
    header = 'query,engine,country,lang,page,type,rank,title,url,snippet,image_url,ai_full_text,source_type\n'
    collection = {'delays_seconds': {'min': 5, 'max': 10}, 'real_clicks': True, 'typed_search': False,
                  'mouse_movement': True, 'irregular_pacing': True, 'typing_errors': False, 'shuffled_order': False, 'breaks': None,
                  'proxies': True, 'proxy_mode': 'list', 'switch_proxy_after_captcha': False,
                  'switch_proxy_after_requests': 0, 'captchas': 2, 'proxy_switches': 0}
    for i in (1, 2):
        path = tmp_path / f'part{i}.zip'
        with _zip.ZipFile(path, 'w') as z:
            z.writestr('rat_results.csv', '﻿' + header + f'"q","Google","de","de",1,organic,{i},"T","https://s.org/{i}","s",,,\n')
            z.writestr('export_manifest.json', json.dumps({'extension_version': '9.9.9', 'collection': collection}))
        with app.app_context():
            assert sv.process_upload_file(sid, str(path))[0]
    with app.app_context():
        study = db.session.get(Study, sid)
        [entry] = json.loads(study.collection_settings)                 # same settings: one entry, counts added
        assert entry['uploads'] == 2 and entry['captchas'] == 4
        from app.utils.methods_record import methods_markdown
        text = methods_markdown(study)
        assert 'pauses of 5-10 s between result pages' in text and 'real browser clicks' in text
        assert 'proxies (list)' in text and '4 captcha(s)' in text and 'mouse movement imitating a person' in text
        assert 'irregular (log-normal) pacing' in text and 'typing errors' not in text


# --- one welcome, one thank-you, texts by page (2026-11-19) ----------------------------------------------

def test_welcome_text_is_on_the_start_page(app, client, make_study):
    sid = make_study(queries=1, results=1, show_description_after_join=True,
                     participant_description='**Hello**, this study is about coffee.')
    page = client.get(f'/join/{sid}?rat_screen=1280').get_data(as_text=True)
    assert '<strong>Hello</strong>, this study is about coffee.' in page
    assert 'Welcome! In this study you rate search results.' not in page
    # who joined via the start page goes straight on: no second welcome page
    client.post(f'/join/{sid}', data={'new': 'y'})
    [pid] = _joined(app, sid)
    page = client.get(f'/assessment/{pid}/{sid}').get_data(as_text=True)
    assert 'Welcome to the Study' not in page
    _drop_joined(app, sid)


def test_panel_participants_still_see_the_welcome_text(app, client, make_study):
    sid = make_study(queries=1, results=1, show_description_after_join=True, participant_description='Panel hello.')
    r = client.get(f'/join/{sid}?rat_screen=1280&PROLIFIC_PID=w1&STUDY_ID=s&SESSION_ID=x')
    page = client.get(r.location).get_data(as_text=True)
    assert 'Panel hello.' in page and 'Welcome to the Study' in page
    with app.app_context():
        p = db.session.query(Participant).filter_by(external_id='w1').one()
        p.studies.clear(); db.session.delete(p); db.session.commit()


def test_own_completion_text_replaces_the_standard_thank_you(app, client, make_study):
    sid = make_study(queries=1, results=1, completion_text='Danke! Ihr Code: ABC123')
    with app.app_context():
        p = new_participant(sid, 1)
        work(sid, p)
        pid = p.id
    _remember(client, pid)
    page = client.get(f'/study/{sid}/assessments/{pid}').get_data(as_text=True)
    assert 'Ihr Code: ABC123' in page and 'Thank you for taking part!' not in page


def test_participant_texts_grouped_by_page():
    from app.utils.i18n import SOURCE_TEXTS, text_sections
    sections = text_sections()
    assert [p for p, _ in sections][:2] == ['Start page, login and access data', 'Consent']
    flat = [t for _, texts in sections for t in texts]
    assert sorted(flat) == sorted(SOURCE_TEXTS) and len(flat) == len(set(flat))
