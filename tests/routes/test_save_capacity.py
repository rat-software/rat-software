"""
Speed of saving result pages and whether a study's pages will be saved in time (app/utils/save_capacity.py):
the warning after a very large upload, the note on the study page and the queue on the system status page.
"""
import io
from datetime import datetime, timedelta

import pytest

from app import db
from app.models import Source, Study, User
from app.utils import save_capacity as cap

from .test_assignment import make_study  # noqa: F401  (fixture)
from .test_results_upload import part_zip, row, uploads  # noqa: F401  (fixture and helpers)

OPEN = (lambda q, p: 0)          # make_study(progress=OPEN): every page still to be saved


def _own(app, sid):
    with app.app_context():
        study = db.session.get(Study, sid)
        study.users.append(User.query.filter_by(email='admin@example.com').first())
        db.session.commit()


@pytest.fixture
def finished_sources(app):
    """n pages finished by the backend, spread over the given hours before now."""
    made = []

    def make(n, hours, now=None):
        now = now or datetime.now()
        with app.app_context():
            for i in range(n):
                s = Source(url=f'https://speed.example/{i}', progress=1,
                           created_at=now - timedelta(hours=hours * i / max(n - 1, 1)))
                db.session.add(s)
                db.session.flush()
                made.append(s.id)
            db.session.commit()
    yield make
    with app.app_context():
        db.session.query(Source).filter(Source.id.in_(made or [-1])).delete(synchronize_session=False)
        db.session.commit()


# --- the queue -------------------------------------------------------------------------------------------

def test_queue_counts_only_pages_the_backend_saves(app, make_study):
    waiting = make_study(queries=2, results=5, progress=OPEN)
    live = make_study(queries=2, results=5, progress=OPEN, live_link_mode=True)
    no_types = make_study(queries=1, results=5, progress=OPEN, types='')
    done = make_study(queries=1, results=5)                                  # all pages saved
    with app.app_context():
        queue = cap.open_pages_by_study()
        assert queue.get(waiting) == 10
        assert live not in queue and no_types not in queue and done not in queue


def test_old_uploads_are_not_in_the_queue(app, make_study):
    sid = make_study(queries=1, results=4, progress=OPEN)
    with app.app_context():
        from app.models import Result
        db.session.query(Result).filter_by(study_id=sid).update({'created_at': datetime.now() - timedelta(days=20)})
        db.session.commit()
        assert sid not in cap.open_pages_by_study(days=14)


# --- the speed -------------------------------------------------------------------------------------------

def test_speed_needs_enough_pages(app, finished_sources):
    finished_sources(5, 1)
    with app.app_context():
        assert cap.save_rate() is None


def test_speed_over_the_working_time(app, finished_sources):
    finished_sources(61, 2)                                   # 61 pages within 2 hours of work
    with app.app_context():
        assert cap.save_rate() == pytest.approx(30.5, rel=0.01)


# --- the estimate ----------------------------------------------------------------------------------------

def test_studies_share_the_speed(app, make_study):
    big = make_study(queries=10, results=10, progress=OPEN)     # 100 pages
    small = make_study(queries=1, results=4, progress=OPEN)     # 4 pages
    with app.app_context():
        queue = {big: 100, small: 4}
        est_small = cap.save_estimate(db.session.get(Study, small), by_study=queue, rate=8)
        est_big = cap.save_estimate(db.session.get(Study, big), by_study=queue, rate=8)
        assert est_small['hours'] == pytest.approx(1.0)        # 4 of its own + 4 of the big study, at 8 per hour
        assert est_big['hours'] == pytest.approx(13.0)         # 100 + 4
        assert not est_small['too_late'] and est_small['studies'] == 2 and est_small['measured']


def test_too_large_for_the_deadline(app, make_study):
    sid = make_study(queries=10, results=10, progress=OPEN)
    with app.app_context():
        est = cap.save_estimate(db.session.get(Study, sid), by_study={sid: 100}, rate=0.2)   # 500 hours
        assert est['too_late']
        text = cap.warning_text(est)
        assert '100 result page(s)' in text and 'about 21 day(s)' in text and '14 days after the upload' in text
        assert cap.warning_text(cap.save_estimate(db.session.get(Study, sid), by_study={sid: 100}, rate=50)) is None


def test_without_a_measured_speed_a_typical_speed_is_assumed(app, make_study):
    sid = make_study(queries=1, results=3, progress=OPEN)
    with app.app_context():
        est = cap.save_estimate(db.session.get(Study, sid), by_study={sid: 3})
        assert est['rate'] == cap.TYPICAL_RATE and not est['measured']


# --- where researchers and admins see it -----------------------------------------------------------------

def test_warning_after_a_too_large_upload(app, auth_client, make_study, uploads, monkeypatch):
    sid = make_study(queries=1, results=1, progress=OPEN)
    _own(app, sid)
    monkeypatch.setattr(cap, 'save_rate', lambda **kw: 0.001)          # a very slow backend
    r = auth_client.post(f'/study/{sid}/upload_results', content_type='multipart/form-data',
                         data={'results_file': (io.BytesIO(part_zip([row(1, 1), row(1, 2)])), 'p.zip')})
    batch = r.location.rstrip('/').rsplit('/', 1)[1]
    auth_client.post(f'/study/{sid}/confirm_upload', data={'filename': batch})
    with auth_client.session_transaction() as s:
        messages = [m for _, m in s.get('_flashes', [])]
    assert any('still have to be saved' in m and 'smaller parts' in m for m in messages), messages


def test_study_page_shows_the_estimate(app, auth_client, make_study, monkeypatch):
    sid = make_study(queries=1, results=3, progress=OPEN)
    _own(app, sid)
    monkeypatch.setattr(cap, 'save_rate', lambda **kw: 120.0)
    page = ' '.join(auth_client.get(f'/study/{sid}').get_data(as_text=True).split())
    assert 'id="save-estimate-note"' in page and 'about 120 pages per hour' in page
    assert 'less than an hour' in page and 'given up' not in page[page.index('id="save-estimate-note"'):][:600]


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


def test_status_page_shows_queue_and_speed(app, auth_client, super_admin, make_study, finished_sources):
    make_study(queries=2, results=5, progress=OPEN)
    finished_sources(61, 2)
    page = ' '.join(auth_client.get('/admin/status').get_data(as_text=True).split())
    card = page[page.index('id="saving-pages"'):page.index('Waiting work')]
    assert 'Pages waiting to be saved' in card and '30 pages per hour' in card
    assert 'Time for the whole queue' in card and 'save_pages_days' in card


def test_ready_item_follows_the_live_progress(app, auth_client, make_study):
    """"Ready to start?" kept the percentage of loading the page while the progress bar went on (local test
    2026-11-27: item 0 %, bar 60 %). The item now has an id the polling script updates."""
    sid = make_study(queries=2, results=3, progress=OPEN, study_mode='human')
    _own(app, sid)
    page = auth_client.get(f'/study/{sid}').get_data(as_text=True)
    assert 'id="ready-pages" data-done="0"' in page
    assert '<span class="rat-ready-where">0% saved or given up' in page
    assert 'id="ready-missing" data-missing=' in page
    assert 'function updateReadyPages(percent)' in page and 'updateReadyPages(percentage);' in page


def test_pages_in_work_are_explained(app, auth_client, make_study):
    """Local test 2026-11-27: after a restart of the backend two pages stayed "in work" for 15 minutes and the bar
    stood at 95 %. The progress answer counts them, the page explains it under the bar."""
    sid = make_study(queries=1, results=3, progress=lambda q, p: 2 if p <= 2 else 1, study_mode='human')
    _own(app, sid)
    data = auth_client.get(f'/study/{sid}/progress').get_json()
    assert data['in_work'] == 2 and data['in_work_minutes'] == 0
    with app.app_context():
        from app.models import Result, ResultSource
        ids = [r.id for r in db.session.query(Result).filter_by(study_id=sid)]
        db.session.query(ResultSource).filter(ResultSource.result_id.in_(ids), ResultSource.progress == 2) \
            .update({'created_at': datetime.now() - timedelta(minutes=17)}, synchronize_session=False)
        db.session.commit()
    data = auth_client.get(f'/study/{sid}/progress').get_json()
    assert data['in_work'] == 2 and data['in_work_minutes'] >= 17
    page = auth_client.get(f'/study/{sid}').get_data(as_text=True)
    assert 'id="in-work-note"' in page and 'function updateInWork(n, minutes)' in page
    assert 'updateInWork(data.in_work || 0, data.in_work_minutes || 0);' in page


def test_failed_pages_note_follows_the_setting(app, auth_client, make_study):
    """"Without Live Link mode they are skipped" was wrong when "Also assess results whose page could not be saved"
    is on: then participants assess them on the live website (local test 2026-11-27)."""
    left_out = make_study(queries=1, results=2, progress=OPEN, study_mode='human', assess_failed=False)
    assessed = make_study(queries=1, results=2, progress=OPEN, study_mode='human', assess_failed=True)
    _own(app, left_out)
    _own(app, assessed)
    page = ' '.join(auth_client.get(f'/study/{left_out}').get_data(as_text=True).split())
    note = page[page.index('id="failed-scrape-warning"'):][:900]
    assert 'and are left out of the assessment.' in note and 'data-rat-go="assess_failed_checkbox"' in note
    assert 'Optional: let participants assess them on the' in note          # recapture is one choice, not a must
    assert f'or <a href="/study/{left_out}/recapture">recapture them with the extension</a>' in note
    page = ' '.join(auth_client.get(f'/study/{assessed}').get_data(as_text=True).split())
    note = page[page.index('id="failed-scrape-warning"'):][:900]
    assert 'participants see the live website instead.' in note and 'left out' not in note
    assert f'Optional: <a href="/study/{assessed}/recapture">recapture them with the extension</a>' in note
    assert 'skipped' not in note


def test_failed_pages_are_listed_by_website(app, auth_client, make_study):
    failed = (lambda q, p: -1)
    sid = make_study(queries=2, results=3, progress=failed, study_mode='human')
    _own(app, sid)
    with app.app_context():
        from app.models import Result, ResultSource
        ids = [r.id for r in db.session.query(Result).filter_by(study_id=sid)]
        db.session.query(ResultSource).filter(ResultSource.result_id.in_(ids)).update({'counter': 3},
                                                                                     synchronize_session=False)
        db.session.commit()
    data = auth_client.get(f'/study/{sid}/progress').get_json()
    assert data['failed_scrape_count'] == 6
    sites = dict(data['failed_sites'])
    assert sites['site0-1.org'] == 1 and len(data['failed_sites']) == 5 and data['failed_sites_more'] == 1
    page = auth_client.get(f'/study/{sid}').get_data(as_text=True)
    assert 'id="failed-scrape-sites"' in page and 'data.failed_sites_more' in page


def test_invitation_lock_and_choice_follow_the_live_progress(app, auth_client, make_study):
    """The invitation stayed "locked" at 100 % until the page was reloaded (local test 2026-11-27): the lock checked
    the progress of loading the page. The polling now updates it, and shows the invite-or-recapture box."""
    sid = make_study(queries=1, results=3, progress=lambda q, p: 0 if p == 1 else 1, study_mode='human')
    _own(app, sid)
    page = auth_client.get(f'/study/{sid}').get_data(as_text=True)
    assert 'currentScrapingProgress = percentage;' in page and 'updateUIState();' in page
    assert 'updateInviteChoice(percentage, data.failed_scrape_count || 0);' in page
    box = page[page.index('id="invite-choice"') - 80:page.index('id="invite-choice"') + 400]
    assert 'd-none' in box and 'id="invite-choice-failed"' in page          # rendered hidden, shown by the polling
    assert 'Or, optionally, recapture them first' in page


def test_advanced_switch_sits_above_what_it_shows(app, auth_client, make_study):
    """The switch stood above step 1, far from the options it shows and hides (all in step 4)."""
    sid = make_study(queries=1, results=1, study_mode='human')
    _own(app, sid)
    page = auth_client.get(f'/study/{sid}').get_data(as_text=True)
    step1 = page.index('id="step-what-participants-assess"')
    step4 = page.index('How much each participant assesses</span>')
    switch = page.index('id="advanced_human_toggle"')
    first_option = page.index('id="adv_workload_group_by_query"')
    assert step1 < step4 < switch < first_option
    assert 'Show advanced options: limits, duplicates, URL and rank filters' in page
