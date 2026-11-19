"""
Pretest (views/assessment.py, pretest()): the whole participant flow of a study as a preview -
welcome, pre-survey, one assessment page per assessable result type, post-survey, end page -
with navigation between the pages. Nothing is saved; only researchers of the study can open it.
"""
import json
import re

from app import db
from app.models import Answer, Study

from .test_assignment import make_study  # noqa: F401  (fixture)

SURVEY = json.dumps([{'id': 'age', 'type': 'short_text', 'title': 'Your age', 'mandatory': False}])


def _owned(app, sid):
    from app.models import User
    with app.app_context():
        study = db.session.get(Study, sid)
        study.users.append(User.query.filter_by(email='admin@example.com').first())
        db.session.commit()


def _text(r):
    return re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', r.get_data(as_text=True)))


def test_all_pages_in_order(app, auth_client, make_study):
    sid = make_study(queries=2, results=2, serps=True, types='organic,serp')
    with app.app_context():
        study = db.session.get(Study, sid)
        study.show_description_after_join = True
        study.participant_description = 'Hello and welcome to our study.'
        study.pre_survey_json = SURVEY
        study.post_survey_json = SURVEY
        db.session.commit()
    _owned(app, sid)
    first = _text(auth_client.get(f'/study/{sid}/pretest'))
    labels = ['1. Start page', '2. Pre-survey', '3. Assessment: Organic result', '4. Assessment: Search result page (SERP)',
              '5. Post-survey', '6. End page']
    for label in labels:
        assert label in first
    assert 'Step 1 of 6' in first
    assert 'Hello and welcome to our study.' in first                     # the welcome text is on the start page
    assert 'Welcome! In this study you rate search results.' not in first
    for step, expect in [(2, 'Your age'), (3, 'site'), (4, 'Search result page'), (5, 'Your age'), (6, 'Finish pretest')]:
        r = auth_client.get(f'/study/{sid}/pretest/{step}')
        assert r.status_code == 200, step
        page = r.get_data(as_text=True)
        assert expect in _text(r) or expect in page
        if step < 6:
            assert f'/study/{sid}/pretest/{step + 1}' in page          # next page
    # the forms go on to the next page instead of saving
    page3 = auth_client.get(f'/study/{sid}/pretest/3').get_data(as_text=True)
    assert f'window.location.href = "/study/{sid}/pretest/4"' in page3
    with app.app_context():
        assert db.session.query(Answer).filter_by(study_id=sid).count() == 0
    # out of range: the nearest page
    assert 'Step 6 of 6' in _text(auth_client.get(f'/study/{sid}/pretest/99'))


def test_only_switched_on_pages(app, auth_client, make_study):
    sid = make_study(queries=1, results=1, types='organic,chatbot')         # no chatbot answers in this study
    _owned(app, sid)
    page = _text(auth_client.get(f'/study/{sid}/pretest'))
    assert '1. Start page' in page and '2. Assessment: Organic result' in page and '3. End page' in page
    assert 'Welcome! In this study you rate search results.' in page and 'Pre-survey' not in page
    assert 'No items yet for: Chatbot answer' in page


def test_not_for_strangers(app, client, auth_client, make_study):
    sid = make_study(queries=1, results=1)
    assert client.get(f'/study/{sid}/pretest').status_code in (302, 401, 403)      # not logged in
    assert auth_client.get(f'/study/{sid}/pretest').status_code in (302, 403, 404)   # not a researcher of the study


def test_study_page_offers_the_full_pretest(app, auth_client, make_study):
    sid = make_study(queries=1, results=1)
    _owned(app, sid)
    page = auth_client.get(f'/study/{sid}').get_data(as_text=True)
    assert 'Run full pretest' in page and f'/study/{sid}/pretest' in page
    # the invitation comes right after the assessment settings, before the classifiers
    assert page.index('id="collapseAssessment"') < page.index('id="section-launch"') < page.index('id="classifiers-card"')
