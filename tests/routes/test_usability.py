"""
Usability: plain wording, consequences before deleting or archiving, reopening, the join page,
next-step checklist, active advanced settings, limit summary, phone layout, readable errors.
"""
import os
import re
from datetime import datetime

import pytest

from app import db
from app.models import Answer, Participant, Query, Result, Study, User

TEMPLATES = os.path.join(os.path.dirname(__file__), '..', '..', 'rat-frontend', 'app', 'templates')


def read(name):
    return open(os.path.join(TEMPLATES, name), encoding='utf-8').read()


def _flashes(client):
    with client.session_transaction() as s:
        return [m for _, m in s.get('_flashes', [])]


@pytest.fixture
def study(app):
    made = []

    def make(**fields):
        with app.app_context():
            s = Study(name=fields.pop('name', 'Coffee study'), status=1, created_at=datetime.now(), visible=True,
                      live_link_mode=True, **fields)
            s.users.append(User.query.filter_by(email='admin@example.com').first())
            db.session.add(s)
            db.session.commit()
            made.append(s.id)
            return s.id
    yield make
    with app.app_context():
        for sid in made:
            db.session.query(Answer).filter_by(study_id=sid).delete()
            db.session.query(Result).filter_by(study_id=sid).delete()
            db.session.query(Query).filter_by(study_id=sid).delete()
            s = db.session.get(Study, sid)
            for p in list(s.participants):
                p.studies.clear()
                db.session.delete(p)
            s.users = []
            db.session.delete(s)
        db.session.commit()


def text(html):
    return re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', html))


def test_no_german_or_jargon_left_in_participant_pages():
    page = read('assessments/assessment.html')
    for old in ('Dieses Element', 'Pretest erfolgreich', 'Asssessment', 'Search Engine Results Page (Snapshot)',
                'The upload might have failed', 'Image not downloaded yet or scraping failed', '> Capture failed'):
        assert old not in page, old
    study_page = read('studies/study.html')
    for old in ('Commit modifications to sync live structures', 'structural parameters', 'distribution channels',
                'asssessments', 'Track Subjects', 'evaluate-target', 'Activate Task (Active)'):
        assert old not in study_page, old


def test_phone_layout_puts_content_first():
    page = read('assessments/assessment.html')
    content = page.index('class="col-12 col-lg-9 order-lg-2 mb-3"')
    questions = page.index('class="col-12 col-lg-3 order-lg-1"')
    # the result comes first in the page source (phones, keyboard, screen readers); questions on the left on wide screens
    assert content < questions
    assert 'max-width: 100% !important;' in page                        # the screenshot fits the column
    assert 'rat-small-screen-hint' in page and "_t('Tap the picture to see the page at full size." in page


def test_delete_dialog_names_what_is_lost(app, auth_client, study):
    sid = study()
    with app.app_context():
        q = Query(query='q', study_id=sid)
        db.session.add(q)
        db.session.flush()
        db.session.add(Result(study_id=sid, query_id=q.id, position=1, url='https://x.org'))
        db.session.commit()
    page = text(auth_client.get(f'/study/{sid}/delete').get_data(as_text=True))
    assert '1 search queries, 1 collected results' in page and 'cannot be undone' in page
    assert 'Type the name of the study to confirm' in page


def test_archive_needs_post_and_can_be_undone(app, auth_client, study):
    sid = study()
    assert auth_client.get(f'/study/{sid}/close').status_code == 405        # no state change by a plain link
    auth_client.post(f'/study/{sid}/close')
    with app.app_context():
        assert db.session.get(Study, sid).status == 4
    page = auth_client.get(f'/study/{sid}').get_data(as_text=True)
    assert 'Reopen study' in page
    auth_client.post(f'/study/{sid}/reopen')
    with app.app_context():
        assert db.session.get(Study, sid).status != 4
    assert 'Study reopened' in ' '.join(_flashes(auth_client))


def test_join_page_shows_the_study_and_explains_the_code(app, client, study, open_studies):
    sid = study(name='Search and health')
    raw = client.get(f'/join/{sid}?rat_screen=1280').get_data(as_text=True)
    page = text(raw)
    assert 'Search and health' in page and 'note both' in page
    assert 'value="Start the study"' in raw and 'value="I have taken part before"' in raw
    r = client.post(f'/join/{sid}', data={'new': 'y'})
    start = text(client.get(r.location).get_data(as_text=True))
    assert 'Search and health' in start and 'Please note your name and code' in start


def test_next_steps_checklist(app, auth_client, study):
    sid = study(study_mode='human')
    page = text(auth_client.get(f'/study/{sid}').get_data(as_text=True))
    assert 'Ready to start?' in page and 'required step(s) missing' in page
    for step in ('Collect search results', 'Choose the result types participants assess', 'Write at least one question',
                 'Run the pretest', 'Write a consent text', 'Completion link for a panel'):
        assert step in page


def test_active_advanced_settings_are_shown(app, auth_client, study):
    sid = study(study_mode='human', result_count=10, limit_per_participant=True, max_results_per_participant=20)
    page = auth_client.get(f'/study/{sid}').get_data(as_text=True)
    # listed next to the switch (not only in a tooltip); the switch opens because of them
    assert 'id="adv-human-active"' in page
    assert ' '.join(page.split('In use:')[1].split()[:8]).startswith('top 10 results only, 20 results per participant')
    assert 'Force group by query ON' not in page                    # hiding no longer changes a setting
    assert 'id="workload-summary"' in page and 'id="workload-conflict"' in page


def test_import_error_is_plain(app, study, tmp_path):
    from app.views.study import process_upload_file
    sid = study()
    bad = tmp_path / 'results.csv'
    bad.write_bytes(b'\x00\x01 not a csv')
    with app.app_context():
        ok, message = process_upload_file(sid, str(bad))
    assert not ok and 'Traceback' not in message and 'Error during processing' not in message


def test_ready_list_links_to_the_settings(auth_client, study_id, app):
    """Local test 2026-11-26: every open item of "Ready to start?" has a "Go there" link to an element on the page."""
    import re
    from app import db
    from app.models import Study
    with app.app_context():
        s = db.session.get(Study, study_id)
        s.study_mode, s.panel_completion_url = 'hybrid', None
        db.session.commit()
    page = auth_client.get(f'/study/{study_id}').get_data(as_text=True)
    anchors = re.findall(r'data-rat-go="([^"]+)"', page)
    assert {'step-questions', 'consent_text', 'step-surveys', 'section-pretest', 'classifiers-card'} <= set(anchors)
    for anchor in anchors:
        assert page.count(f'id="{anchor}"') == 1, anchor                 # the place exists, exactly once
    assert "document.addEventListener('click'" in page and 'window.ratCards.reveal(target)' in page
