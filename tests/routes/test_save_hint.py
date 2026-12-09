"""
Study page (local test 2026-11-25): when no result pages are saved because no result type or classifier needs them,
a clear warning with a way to step 1 is shown; while pages are open, the deadline (upload + SAVE_PAGES_DAYS) is shown.
"""
from datetime import datetime, timedelta

import pytest

from app import db


@pytest.fixture
def study_with_open_results(app, study_id):
    from app.models import Query, Result, ResultSource, Study
    with app.app_context():
        s = db.session.get(Study, study_id)
        s.live_link_mode = False
        s.study_mode = 'hybrid'
        s.assessable_result_types_text = ''
        q = Query(query='kaffee', study_id=study_id)
        db.session.add(q); db.session.flush()
        uploaded = datetime.now() - timedelta(days=3)
        r1 = Result(study_id=study_id, query_id=q.id, position=1, url='https://a.org/', engine_text='Google', created_at=uploaded)
        r2 = Result(study_id=study_id, query_id=q.id, position=2, url='https://b.org/', engine_text='Google',
                    created_at=uploaded + timedelta(hours=1))
        db.session.add_all([r1, r2]); db.session.flush()
        db.session.add(ResultSource(result_id=r2.id, progress=1, counter=1))      # saved: not open
        db.session.commit()
        yield study_id, uploaded
        ResultSource.query.filter(ResultSource.result_id.in_([r1.id, r2.id])).delete(synchronize_session=False)
        Result.query.filter(Result.id.in_([r1.id, r2.id])).delete(synchronize_session=False)
        db.session.delete(db.session.get(Query, q.id))
        s = db.session.get(Study, study_id)
        s.live_link_mode = True
        db.session.commit()


def test_deadline_of_the_earliest_open_result(app, study_with_open_results):
    from app.models import Study
    from app.utils.collection import save_deadline
    study_id, uploaded = study_with_open_results
    with app.app_context():
        deadline, open_pages = save_deadline(db.session.get(Study, study_id), days=14)
    assert open_pages == 1                                             # the saved one does not count
    assert abs((deadline - (uploaded + timedelta(days=14))).total_seconds()) < 1


def test_page_warns_when_nothing_is_saved_and_shows_the_deadline(auth_client, study_with_open_results):
    study_id, uploaded = study_with_open_results
    html = auth_client.get(f'/study/{study_id}').get_data(as_text=True)
    assert 'No result pages are being saved yet.' in html
    assert 'href="#step-what-participants-assess"' in html and 'id="step-what-participants-assess"' in html
    assert (uploaded + timedelta(days=14)).strftime('%Y-%m-%d %H:%M') in html
    assert 'page(s) can still be saved until' in html


def test_no_deadline_in_live_link_mode(app, study_id):
    from app.models import Study
    from app.utils.collection import save_deadline
    with app.app_context():
        s = db.session.get(Study, study_id)
        assert s.live_link_mode is True                                # fixture default
        assert save_deadline(s) is None


def _area_and_bar(html):
    import re
    area = re.search(r'<div id="download-progress-area" class="([^"]*)"', html).group(1)
    bar = re.search(r'<div id="progress-bar-elements" class="([^"]*)"', html).group(1)
    needs = re.search(r'data-needs-pages="(\d)"', html).group(1)
    return 'd-none' not in area, 'd-none' not in bar, needs


def test_nothing_needed_shows_the_warning_but_no_progress_bar(auth_client, study_with_open_results):
    study_id, _ = study_with_open_results
    html = auth_client.get(f'/study/{study_id}').get_data(as_text=True)
    assert _area_and_bar(html) == (True, False, '0')
    assert 'No result pages are being saved yet.' in html


def test_needed_pages_show_the_progress_bar(app, auth_client, study_with_open_results):
    from app.models import Study
    study_id, _ = study_with_open_results
    with app.app_context():
        db.session.get(Study, study_id).assessable_result_types_text = 'organic'
        db.session.commit()
    html = auth_client.get(f'/study/{study_id}').get_data(as_text=True)
    assert _area_and_bar(html) == (True, True, '1')
    assert 'No result pages are being saved yet.' not in html


def test_script_follows_the_same_rule():
    import os
    src = open(os.path.join(os.path.dirname(__file__), '..', '..', 'rat-frontend', 'app', 'templates', 'studies',
                            'study.html'), encoding='utf-8').read()
    assert src.count('const showProgress = showArea && studyNeedsPages();') == 2     # scenario switch and status poll
    assert 'if (!showArea && !showFailed)' in src and 'if (!showArea && !hasVisibleFailedWarning)' in src


def test_note_follows_the_scenario(app, auth_client, study_with_open_results):
    """Automatic classification has no step 1: the note pointed there (local test 2026-11-30, "why does saving not
    start?"). Now it names the classifiers there, and both ways in a hybrid study."""
    from app.models import Study
    study_id, _ = study_with_open_results

    def note(mode):
        with app.app_context():
            db.session.query(Study).filter_by(id=study_id).update({'study_mode': mode})
            db.session.commit()
        db.session.expire_all()          # the test client's session still holds the study of the request before
        html = auth_client.get(f'/study/{study_id}').get_data(as_text=True)
        start = html.index('id="pages-wait-note"')
        return ' '.join(html[start:html.index('id="save-deadline-note"', start)].split())

    text = note('algorithmic')
    assert 'choose a classifier (e.g. SEO Score, Readability) or an LLM task' in text
    assert 'data-rat-go="classifiers-card"' in text and 'step 1' not in text
    text = note('hybrid')
    assert 'Choose result types (step 1)' in text and 'Choose classifiers' in text
    text = note('human')
    assert 'Choose result types (step 1)' in text and 'Choose classifiers' not in text


def test_classification_study_saves_pages(app, auth_client, study_with_open_results):
    """A new study starts with Live Link mode on; in "Automatic Classification" the switch is hidden and was not
    saved, so the backend never saved a page (local test 2026-11-30, study 32). Saving the settings now switches
    Live Link mode off in that scenario."""
    from app.models import Study
    study_id, _ = study_with_open_results
    with app.app_context():
        db.session.query(Study).filter_by(id=study_id).update({'live_link_mode': True, 'study_mode': 'unselected'})
        db.session.commit()
    db.session.expire_all()
    r = auth_client.post(f'/study/{study_id}/update_settings',
                         data={'study_mode': 'algorithmic', 'sections_sent': 'classifiers'})
    assert r.status_code in (200, 302)
    with app.app_context():
        study = db.session.get(Study, study_id)
        assert study.study_mode == 'algorithmic' and study.live_link_mode is False
    from app.utils.readiness import readiness
    with app.app_context():
        items = readiness(db.session.get(Study, study_id), True, 0)
        where = next(i[3] for i in items if i[0] == 'Choose classifiers or LLM tasks')
    assert 'result pages are saved once a classifier needs them' in where


def test_assistant_classification_study_saves_pages(app):
    from app.models import Study
    from app.utils import study_setup
    with app.app_context():
        study = Study(live_link_mode=True)
        study_setup.apply_answers(study, {'goal': 'classify'}, dry_run=True)
        assert study.study_mode == 'algorithmic' and study.live_link_mode is False


def test_migration_switches_live_link_off_for_classification():
    import os
    path = os.path.join(os.path.dirname(__file__), '..', '..', 'rat-frontend', 'migrations', 'versions',
                        '0022_classification_saved_pages.py')
    text = open(path, encoding='utf-8').read()
    assert "down_revision = '0021_mobile_sources'" in text
    assert "UPDATE study SET live_link_mode = FALSE WHERE study_mode = 'algorithmic' AND live_link_mode" in text
    assert "study_mode = 'hybrid' AND live_link_mode" in text and 'NOT EXISTS (SELECT 1 FROM answer' in text



def test_no_live_link_in_hybrid_either(app, auth_client, study_with_open_results):
    """Live Link mode only in "Human Assessment": hybrid studies keep saved pages also when the form says live."""
    from app.models import Study
    study_id, _ = study_with_open_results
    r = auth_client.post(f'/study/{study_id}/update_settings',
                         data={'study_mode': 'hybrid', 'sections_sent': ['design', 'classifiers'], 'live_link_mode': 'y'})
    assert r.status_code in (200, 302)
    db.session.expire_all()
    with app.app_context():
        assert db.session.get(Study, study_id).live_link_mode is False
    r = auth_client.post(f'/study/{study_id}/update_settings',
                         data={'study_mode': 'human', 'sections_sent': ['design'], 'live_link_mode': 'y'})
    db.session.expire_all()
    with app.app_context():
        assert db.session.get(Study, study_id).live_link_mode is True          # human assessment may use it


def test_classifier_card_says_when_pages_are_saved(app, auth_client, study_with_open_results):
    from app.models import Study
    study_id, _ = study_with_open_results
    with app.app_context():
        db.session.query(Study).filter_by(id=study_id).update({'study_mode': 'algorithmic', 'live_link_mode': False})
        db.session.commit()
    db.session.expire_all()
    html = ' '.join(auth_client.get(f'/study/{study_id}').get_data(as_text=True).split())
    note = html[html.index('id="classifier-pages-note"'):][:1500]
    assert 'RAT saves the result pages only once at least one classifier or LLM task is chosen' in note
    assert 'Live Link mode is only available in "Human Assessment"' in note
    assert 'No classifier chosen yet.' in note and 'alert-warning' in html[html.index('id="classifier-pages-note"') - 80:
                                                                            html.index('id="classifier-pages-note"')]


def test_assistant_hybrid_study_has_no_live_link(app):
    from app.models import Study
    from app.utils import study_setup
    with app.app_context():
        study = Study(live_link_mode=True)
        study_setup.apply_answers(study, {'goal': 'hybrid', 'view': 'live'}, dry_run=True)
        assert study.study_mode == 'hybrid' and study.live_link_mode is False


def test_live_link_is_offered_as_a_way_out_only_in_human_assessment(app):
    from app.models import Study
    from app.utils.readiness import readiness
    with app.app_context():
        for mode, offered in (('human', True), ('hybrid', False)):
            study = Study(study_mode=mode, live_link_mode=False, assessable_result_types_text='organic')
            item = next(i for i in readiness(study, True, 40) if i[0] == 'Wait until the result pages are saved')
            assert ('or use Live Link mode' in item[3]) is offered, mode


def test_ready_list_for_every_scenario_is_on_the_page(app, auth_client, study_with_open_results):
    """"Ready to start?" changed only after saving the scenario, while the rest of the page followed the menu at
    once. The page now holds the list of every scenario and shows the chosen one (marked "not saved yet")."""
    from app.models import Study
    study_id, _ = study_with_open_results
    with app.app_context():
        db.session.query(Study).filter_by(id=study_id).update({'study_mode': 'human'})
        db.session.commit()
    db.session.expire_all()
    html = auth_client.get(f'/study/{study_id}').get_data(as_text=True)
    for mode in ('unselected', 'algorithmic', 'human', 'hybrid'):
        assert f'data-rat-ready-mode="{mode}"' in html
    start = html.index('data-rat-ready-mode="algorithmic"')
    variant = html[start - 60:html.index('data-rat-ready-mode="human"')]
    assert 'd-none' in variant and 'scenario not saved yet' in variant and 'Choose classifiers or LLM tasks' in variant
    saved = html[html.index('data-rat-ready-mode="human"') - 60:html.index('data-rat-ready-mode="hybrid"')]
    assert 'd-none' not in saved[:120] and 'scenario not saved yet' not in saved
    assert html.count('id="ready-missing"') <= 1 and html.count('id="ready-pages"') <= 1    # ids only once


def test_open_pages_follow_the_polling(app, auth_client, study_with_open_results):
    # local test 2026-12-04: "4 page(s) can still be saved until ..." stayed next to a progress bar at 100 %: the
    # note was written when the page was loaded, the bar follows the polling
    from app.models import Result, ResultSource
    study_id, _ = study_with_open_results
    assert auth_client.get(f'/study/{study_id}/progress').get_json()['open_pages'] == 1
    page = auth_client.get(f'/study/{study_id}').get_data(as_text=True)
    assert '<span id="save-deadline-count">1</span> page(s) can still be saved' in page
    assert "deadlineNote.classList.toggle('d-none', data.open_pages === 0);" in page
    with app.app_context():
        open_result = Result.query.filter_by(study_id=study_id, url='https://a.org/').one()
        db.session.add(ResultSource(result_id=open_result.id, progress=1, counter=1))
        db.session.commit()
    assert auth_client.get(f'/study/{study_id}/progress').get_json()['open_pages'] == 0


def test_go_there_always_frames_the_card_of_the_setting(app, auth_client, study_with_open_results):
    # local test 2026-12-04: "Go there" for step 2 framed the question card, for step 1 only a heading
    from app.models import Study
    from app.utils.readiness import readiness
    study_id, _ = study_with_open_results
    page = auth_client.get(f'/study/{study_id}').get_data(as_text=True)
    assert 'id="assessable-result-types-card"' in page
    assert "const segment = target.closest('[data-rat-segment]')" in page and page.count('data-rat-segment>') >= 4
    assert "segment.classList.add('rat-go-target');" in page
    assert page.count('data-rat-go="assessable-result-types-card"') >= 1          # also "Choose result types (step 1)"
    with app.app_context():
        items = readiness(db.session.get(Study, study_id), True, 100, mode='human')
    step1 = next(i for i in items if i[0] == 'Choose the result types participants assess')
    assert step1[-1] == 'assessable-result-types-card'


def test_saved_questions_update_the_ready_list(app, auth_client, study_with_open_results):
    # local test 2026-12-09: after saving the first question in the question editor, "Write at least one question"
    # stayed red until the page was reloaded: questions are saved on their own, the list was written at page load
    from app.models import Study
    study_id, _ = study_with_open_results
    with app.app_context():
        db.session.query(Study).filter_by(id=study_id).update({'study_mode': 'human'})
        db.session.commit()
    db.session.expire_all()
    html = auth_client.get(f'/study/{study_id}').get_data(as_text=True)
    assert 'data-rat-ready-step="step-questions" data-rat-ready-level="required" data-rat-ready-done="0"' in html
    # the surveys are saved in the same editor: their (optional) step follows too
    assert 'data-rat-ready-step="step-surveys" data-rat-ready-level="optional"' in html
    assert "setReadyStep('step-surveys'" in html
    assert 'class="rat-ready-status' in html or 'rat-ready-status"' in html
    start = html.index('data-rat-ready-step="step-questions"')
    assert 'rat-ready-go-wrap' in html[start:start + 900]
    assert "setReadyStep('step-questions', hasMainQuestions)" in html
    assert 'let hasMainQuestions' in html


def test_question_cards_say_they_are_saved_separately(app, auth_client, study_with_open_results):
    # local test 2026-12-09: "Save study settings" did not react to new questions, which was confusing
    study_id, _ = study_with_open_results
    html = auth_client.get(f'/study/{study_id}').get_data(as_text=True)
    assert html.count('rat-saved-separately') == 2                  # main questions and surveys
    for start in (html.index('id="step-questions"'), html.index('id="step-surveys"')):
        card = html[start:start + 3000]
        assert 'Save questions' in card[card.index('rat-saved-separately'):][:300]
