"""
UX walk-through 2026-11-26, last part: the progress bar matches the line above it, the pretest shows the
participant frame in the study language, a slimmer dashboard, units in the participant list and a readable
import preview.
"""
import io
import re
from datetime import datetime

from app import db
from app.models import Answer, Study, User

from .test_assignment import make_study  # noqa: F401  (fixture)
from .test_results_upload import part_zip, row, uploads  # noqa: F401  (fixture and helpers)


def _own(app, sid):
    with app.app_context():
        study = db.session.get(Study, sid)
        study.users.append(User.query.filter_by(email='admin@example.com').first())
        db.session.commit()


def _join(client, sid):
    r = client.post(f'/join/{sid}', data={'new': 'y'})
    return int(r.location.rstrip('/').rsplit('/', 1)[1])


def _bar(page):
    return int(re.search(r'role="progressbar" style="width: (\d+)%', page).group(1))


# --- progress bar ---------------------------------------------------------------------------------------

def test_progress_bar_counts_the_current_search_query(app, client, make_study):
    sid = make_study(queries=3, results=4, live_link_mode=True)
    pid = _join(client, sid)
    page = client.get(f'/assessment/{pid}/{sid}', follow_redirects=True).get_data(as_text=True)
    assert 'Search query 1 of 3 · result 1 of 4' in page and _bar(page) == 0
    with app.app_context():
        q_ids = [a.question_id for a in db.session.query(Answer).filter_by(participant_id=pid, status=0)]
    client.post(f'/assessment/{pid}/{sid}', data={f'question_{q}': 'true' for q in q_ids} | {'submit': '1'})
    page = client.get(f'/assessment/{pid}/{sid}', follow_redirects=True).get_data(as_text=True)
    assert 'result 2 of 4' in page and _bar(page) == 25          # 1 of 4 in this query (before: 8 % of all)


# --- pretest --------------------------------------------------------------------------------------------

def test_pretest_shows_the_participant_frame_and_language(app, auth_client, make_study):
    survey = '[{"id": "q_pre_a", "title": "Alter", "type": "short_text", "mandatory": false}]'
    sid = make_study(queries=1, results=1, live_link_mode=True, participant_language='de', pre_survey_json=survey)
    _own(app, sid)
    start = auth_client.get(f'/study/{sid}/pretest').get_data(as_text=True)
    assert 'Studie starten' in start                              # before: English on every pretest page
    assert 'Roadmap' not in start and 'New Query Sampler' not in start     # participant frame, no researcher menu
    assert 'Pretest' in start and 'Exit' in start                 # the pretest bar leads back to the study
    survey_page = auth_client.get(f'/study/{sid}/pretest/2').get_data(as_text=True)
    assert 'Ein paar Fragen vorab' in survey_page and '[PRETEST]' not in survey_page


def test_single_preview_pages_use_the_study_language(app, auth_client, make_study):
    survey = '[{"id": "q_pre_a", "title": "Alter", "type": "short_text", "mandatory": false}]'
    sid = make_study(queries=1, results=1, live_link_mode=True, participant_language='de', post_survey_json=survey)
    _own(app, sid)
    page = auth_client.get(f'/study/{sid}/preview/survey/post').get_data(as_text=True)
    assert 'Ein paar Fragen zum Schluss' in page


# --- dashboard ------------------------------------------------------------------------------------------

def test_dashboard_without_the_email_card(app, auth_client, make_study):
    sid = make_study(queries=1, results=1)
    _own(app, sid)
    page = auth_client.get('/dashboard').get_data(as_text=True)
    assert 'E-Mail:' not in page and 'Welcome to RAT' not in page
    assert 'Try the example study' not in page                    # with studies: only in the account menu
    assert 'Add the example study' in page
    head = page[page.index('id="rat-studies"'):page.index('id="rat-studies"') + 600]
    assert '/study/new' in head and 'New study' in head


def test_dashboard_welcome_for_newcomers(app):
    from flask_security import hash_password
    with app.app_context():
        u = User(email='newcomer-dash@example.com', password=hash_password('x'), active=True,
                 confirmed_at=datetime.now(), fs_uniquifier='newcomer-dash', example_study_created=True)
        db.session.add(u)
        db.session.commit()
        uid = u.id
    try:
        c = app.test_client()
        with c.session_transaction() as s:
            s['_user_id'] = 'newcomer-dash'
            s['_fresh'] = True
        page = c.get('/dashboard').get_data(as_text=True)
        assert 'Welcome to RAT' in page and 'Create your first study' in page and 'E-Mail:' not in page
        card = page[page.index('Welcome to RAT'):page.index('Tools & Extensions')]
        assert 'Try the example study' in card and 'action="/account/example-study"' in card
    finally:
        with app.app_context():
            db.session.delete(db.session.get(User, uid))
            db.session.commit()


# --- participant list -----------------------------------------------------------------------------------

def test_participant_list_names_the_unit(app, auth_client, make_study):
    by_query = make_study(queries=1, results=1)
    by_result = make_study(queries=1, results=1, group_by_query=False)
    _own(app, by_query)
    _own(app, by_result)
    page = auth_client.get(f'/study/{by_query}/participants').get_data(as_text=True)
    assert 'Finished <span class="fw-normal text-muted small">(search queries)</span>' in page
    page = auth_client.get(f'/study/{by_result}/participants').get_data(as_text=True)
    assert 'Finished <span class="fw-normal text-muted small">(results)</span>' in page


# --- import preview -------------------------------------------------------------------------------------

def test_import_preview_leaves_out_empty_columns(app, auth_client, make_study, uploads):
    sid = make_study(queries=1, results=1)
    _own(app, sid)
    r = auth_client.post(f'/study/{sid}/upload_results', content_type='multipart/form-data',
                         data={'results_file': (io.BytesIO(part_zip([row(1, 1), row(1, 2)])), 'p.zip')})
    page = auth_client.get(r.location).get_data(as_text=True)
    head = page[page.index('<thead'):page.index('</thead>')]
    assert '>url<' in head and '>title<' in head
    assert '>image_url<' not in head and '>ai_full_text<' not in head      # empty in every example row
    assert 'text-truncate' in page


# --- example study --------------------------------------------------------------------------------------

def test_example_study_says_why_it_has_no_classifiers(app, auth_client, make_study):
    example = make_study(queries=1, results=1, live_link_mode=True, is_example=True)
    other = make_study(queries=1, results=1)
    _own(app, example)
    _own(app, other)
    page = auth_client.get(f'/study/{example}').get_data(as_text=True)
    assert 'Classifiers (SEO, readability, LLM tasks) need saved pages' in page
    assert '/help/classifiers' in page
    assert 'Classifiers (SEO, readability, LLM tasks) need saved pages' not in \
        auth_client.get(f'/study/{other}').get_data(as_text=True)
