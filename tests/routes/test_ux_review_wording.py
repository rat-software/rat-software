"""
UX walk-through 2026-11-26, second part: the analysis page uses the study page's words, the participant start
page leads straight into the study, and the upload card starts with the upload (archiving moved to Actions).
"""
from datetime import datetime

from app import db
from app.models import Study, User

from .test_assignment import make_study, new_participant  # noqa: F401  (fixture and helpers)


def _own(app, sid):
    with app.app_context():
        study = db.session.get(Study, sid)
        study.users.append(User.query.filter_by(email='admin@example.com').first())
        db.session.commit()


def _join(client, sid):
    r = client.post(f'/join/{sid}', data={'new': 'y'})
    return int(r.location.rstrip('/').rsplit('/', 1)[1])


# --- analysis page ---------------------------------------------------------------------------------------

def test_analysis_uses_the_study_page_words(app, make_study):
    sid = make_study(queries=2, results=2, ai=True)
    with app.app_context():
        from app.views.analysis_func import get_evaluation_stats, get_result_stats
        study = db.session.get(Study, sid)
        stats = get_result_stats(study)
        assert stats['Search Queries'] == 2 and stats['Organic Results'] == 4 and stats['AI Overviews'] == 2
        assert 'Pages Saved' in stats
        assert not {'Queries', 'Total Standard Results Found', 'AI Answers Collected', 'Collection Status'} & set(stats)
        ev = get_evaluation_stats(study)
        assert 'Assessed' in ev and 'Results Skipped' in ev and 'Evaluation Status' not in ev


def test_analysis_widget_titles(app, auth_client, make_study):
    sid = make_study(queries=1, results=1, study_mode='human')
    _own(app, sid)
    page = auth_client.get(f'/{sid}/analysis').get_data(as_text=True)
    assert 'Collected results' in page and 'Assessment progress' in page
    assert 'Results Statistics' not in page and 'Evaluation Statistics' not in page


# --- participant start page ------------------------------------------------------------------------------

def test_start_page_leads_straight_into_the_study(app, client, make_study):
    sid = make_study(queries=3, results=1, live_link_mode=True, participant_title='Search study')
    pid = _join(client, sid)
    page = client.get(f'/participant/{pid}').get_data(as_text=True)
    assert 'Assigned Studies' not in page                      # one study: no list heading
    assert 'Search study' in page and '0 / 3 search queries completed' in page
    assert 'Start the study' in page
    assert 'out of' not in page                                # the old English-only tooltip is gone


def test_start_page_says_continue_and_done(app, client, make_study):
    sid = make_study(queries=2, results=1, live_link_mode=True)
    pid = _join(client, sid)
    client.get(f'/assessment/{pid}/{sid}', follow_redirects=True)
    from app.models import Answer
    with app.app_context():
        first = db.session.query(Answer).filter_by(participant_id=pid, status=0).all()
        q_ids = [a.question_id for a in first]
    client.post(f'/assessment/{pid}/{sid}', data={f'question_{q}': 'true' for q in q_ids} | {'submit': '1'})
    page = client.get(f'/participant/{pid}').get_data(as_text=True)
    assert '1 / 2 search queries completed' in page and '>\n              Continue' in page


def test_start_page_in_the_study_language(app, client, make_study):
    sid = make_study(queries=2, results=1, live_link_mode=True, participant_language='de', group_by_query=False)
    pid = _join(client, sid)
    page = client.get(f'/participant/{pid}').get_data(as_text=True)
    assert 'Ergebnisse abgeschlossen' in page and 'Studie starten' in page


# --- study page: upload card and Actions -----------------------------------------------------------------

def test_archive_is_in_the_actions_menu(app, auth_client, make_study):
    sid = make_study(queries=1, results=1)
    _own(app, sid)
    page = auth_client.get(f'/study/{sid}').get_data(as_text=True)
    actions = page[page.index('dropdown-menu dropdown-menu-end'):page.index('Delete Study')]
    assert 'data-bs-target="#closeStudy"' in actions
    assert page.count('data-bs-target="#closeStudy"') == 1               # no second button in the upload card
    assert 'Upload extension results' in page


def test_tips_only_before_the_first_upload(app, auth_client, make_study):
    with_data = make_study(queries=1, results=1)
    _own(app, with_data)
    page = auth_client.get(f'/study/{with_data}').get_data(as_text=True)
    assert 'Need to generate search queries first?' not in page and 'How it works:' not in page
    assert 'Standalone Extension Usage' not in page
    with app.app_context():
        empty = Study(name='Empty', status=0, created_at=datetime.now(), visible=True)
        empty.users.append(User.query.filter_by(email='admin@example.com').first())
        db.session.add(empty)
        db.session.commit()
        eid = empty.id
    try:
        page = auth_client.get(f'/study/{eid}').get_data(as_text=True)
        assert 'Need to generate search queries first?' in page and 'How it works:' in page
        assert 'data-bs-target="#closeStudy"' not in page                # nothing to archive yet
    finally:
        with app.app_context():
            s = db.session.get(Study, eid)
            s.users.clear()
            db.session.delete(s)
            db.session.commit()
