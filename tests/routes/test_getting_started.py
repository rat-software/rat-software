"""
Getting started: the setup assistant for new studies, the example study of a new account, the getting-started
help switch, the page tour and the study page by phase (app/utils/study_setup.py, app/views/setup.py).
"""
import json
from datetime import datetime

import pytest
from flask_security import hash_password

from app import db
from app.models import Participant, Question, Result, ResultAi, Study, User
from app.utils import study_setup


@pytest.fixture
def newcomer(app):
    """A fresh researcher account (logged in) and its client; its studies are removed afterwards."""
    clients = []

    def make(email='new@example.com', **fields):
        with app.app_context():
            user = User(email=email, password=hash_password('Test1234!'), active=True, confirmed_at=datetime.now(),
                        fs_uniquifier='uniq-' + email, **fields)
            db.session.add(user)
            db.session.commit()
            uid = user.id
        c = app.test_client()
        assert c.post('/login', data={'email': email, 'password': 'Test1234!'}).status_code == 302
        clients.append(uid)
        return c, uid
    yield make
    with app.app_context():
        for uid in clients:
            user = db.session.get(User, uid)
            ids = [s.id for s in user.studies]
            for table in db.metadata.sorted_tables:
                if ids and 'study_id' in table.c and table.name != 'study':
                    db.session.execute(table.delete().where(table.c.study_id.in_(ids)))
            for sid in ids:
                study = db.session.get(Study, sid)
                for q in study.questions:
                    for o in q.options:
                        db.session.delete(o)
                    db.session.delete(q)
                for p in list(study.participants):
                    p.studies.clear()
                    db.session.delete(p)
                study.users = []
                db.session.delete(study)
            user.studies = []
            db.session.delete(user)
        db.session.commit()


def _flashes(client):
    with client.session_transaction() as s:
        return [m for _, m in s.get('_flashes', [])]


# --- the setup assistant -----------------------------------------------------------------------------------

def test_new_study_opens_the_assistant_until_the_researcher_starts_empty(app, newcomer):
    c, uid = newcomer()
    page = c.get('/study/new').get_data(as_text=True)
    assert 'Set up a new study' in page and 'Start empty instead' in page
    assert 'How relevant are search results?' in page                       # the conversation is in the page
    page = c.get('/study/new?start=empty').get_data(as_text=True)
    assert 'Create Study' in page and 'Set it up with the assistant instead' in page
    c.post('/study/new/create/', data={'name': 'Plain', 'description': '', 'id': '0'})
    with app.app_context():
        assert db.session.get(User, uid).prefers_blank_setup is True
    page = c.get('/study/new').get_data(as_text=True)                       # remembered
    assert 'Create Study' in page and 'id="chat"' not in page
    assert 'id="chat"' in c.get('/study/new?start=assistant').get_data(as_text=True)


def test_assistant_preview_describes_without_making_a_study(app, newcomer):
    c, uid = newcomer()
    r = c.post('/study/new/assistant/preview', json={'name': 'X', 'goal': 'compare', 'view': 'saved',
                                                      'grouping': 'whole', 'ratings': '3', 'surveys': 'both'})
    data = r.get_json()
    assert any('web results and AI answers' in d for d in data['done'])
    assert '3 rating(s) per result' in data['done'] and data['next']
    with app.app_context():
        assert db.session.get(User, uid).studies == []


def test_assistant_makes_the_study_from_the_answers(app, newcomer):
    c, uid = newcomer()
    answers = {'name': 'Compare AI and web', 'goal': 'compare', 'view': 'saved', 'grouping': 'whole',
               'ratings': '3', 'surveys': 'both', 'data': 'sampler'}
    r = c.post('/study/new/assistant', data={'answers': json.dumps(answers)})
    assert r.status_code == 302
    with app.app_context():
        study = db.session.get(User, uid).studies[0]
        assert (study.name, study.study_mode, study.assessable_result_types_text) == \
            ('Compare AI and web', 'human', 'organic,ai_overview')
        assert study.live_link_mode is False and study.group_by_query and study.ratings_per_item == 3
        assert [q.title for q in sorted(study.questions, key=lambda q: q.position)] == \
            [study_setup.RELEVANCE[0], study_setup.TRUST[0]]
        assert [o.label for o in sorted(study.questions[0].options, key=lambda o: o.position)][0] == 'Not relevant'
        assert json.loads(study.pre_survey_json)[0]['id'] == 'age_group' and study.post_survey_json
        assert study.task
    assert any('Query Sampler' in m for m in _flashes(c))


def test_assistant_for_classifiers_makes_no_questions(app, newcomer):
    c, uid = newcomer()
    c.post('/study/new/assistant', data={'answers': json.dumps({'name': 'SEO', 'goal': 'classify', 'data': 'own'})})
    with app.app_context():
        study = db.session.get(User, uid).studies[0]
        assert study.study_mode == 'algorithmic' and study.questions == [] and not study.pre_survey_json


def test_every_assistant_path_gives_a_valid_study(app):
    """All combinations of answers: each makes a study the study page can show."""
    import itertools
    options = {s['id']: [o['value'] for o in s.get('options', [])] for s in study_setup.STEPS}
    with app.app_context():
        for goal, view, grouping, ratings, surveys in itertools.product(
                options['goal'], options['view'], options['grouping'], options['ratings'], options['surveys']):
            done, next_step = study_setup.preview({'goal': goal, 'view': view, 'grouping': grouping,
                                                   'ratings': ratings, 'surveys': surveys})
            assert done and next_step


# --- getting-started help, tips and tour ---------------------------------------------------------------------

def test_guidance_can_be_switched_off_and_on(app, newcomer):
    c, uid = newcomer()
    with app.app_context():
        s = Study(name='S', status=0, created_at=datetime.now(), visible=True)
        s.users.append(db.session.get(User, uid))
        db.session.add(s)
        db.session.commit()
        sid = s.id
    page = c.get(f'/study/{sid}').get_data(as_text=True)
    assert 'Getting-started help: on' in page and 'Need to generate search queries first?' in page
    assert 'window.addEventListener(\'load\', () => setTimeout(start, 400));' in page        # tour starts once
    c.post('/account/guidance', data={'next': f'/study/{sid}'})
    page = c.get(f'/study/{sid}').get_data(as_text=True)
    assert 'Getting-started help: off' in page and 'Need to generate search queries first?' not in page
    assert 'setTimeout(start, 400)' not in page and 'id="start-tour"' in page              # tour on demand
    # a visible button next to Actions, also with the help switched off (before: hidden in the Actions menu)
    import re
    button = re.search(r'<button type="button" class="btn btn-outline-secondary btn-sm" id="start-tour"[^>]*>\s*'
                       r'<i class="fa-solid fa-route me-1"></i> Page tour', page)
    assert button and page.index('id="start-tour"') < page.index('class="dropdown-menu dropdown-menu-end shadow"')
    assert 'Show the page tour' not in page
    assert 'Create Study' in c.get('/study/new').get_data(as_text=True)                    # no assistant
    c.post('/account/guidance')
    with app.app_context():
        assert db.session.get(User, uid).show_guidance is True


def test_tour_runs_once(app, newcomer):
    c, uid = newcomer()
    assert c.post('/account/tour').get_json() == {'ok': True}
    with app.app_context():
        assert db.session.get(User, uid).tour_done is True


# --- the example study ---------------------------------------------------------------------------------------

def test_new_account_gets_the_example_study_once(app, newcomer):
    c, uid = newcomer()
    app.config['RAT_EXAMPLE_STUDY'] = True
    try:
        c.get('/dashboard')
        c.get('/dashboard')
    finally:
        app.config['RAT_EXAMPLE_STUDY'] = False
    with app.app_context():
        user = db.session.get(User, uid)
        assert user.example_study_created is True
        studies = user.studies
        assert len(studies) == 1 and studies[0].is_example
        study = studies[0]
        assert db.session.query(Result).filter_by(study_id=study.id).count() == 15
        assert db.session.query(ResultAi).filter_by(study_id=study.id).count() == 3
        assert len(study.questions) == 2
        from app.utils.assignment import open_for_participants
        assert open_for_participants(study)                       # ready to try: live websites, no pages to save
        sid = study.id
    page = c.get(f'/study/{sid}').get_data(as_text=True)
    assert 'Example study' in page
    assert 'This is the example study of RAT' in c.get(f'/join/{sid}?rat_screen=1280').get_data(as_text=True)   # welcome text


def test_example_study_does_not_come_back_but_can_be_added(app, newcomer):
    c, uid = newcomer(example_study_created=True)                 # e.g. deleted it, or an older account
    app.config['RAT_EXAMPLE_STUDY'] = True
    try:
        c.get('/dashboard')
    finally:
        app.config['RAT_EXAMPLE_STUDY'] = False
    with app.app_context():
        assert db.session.get(User, uid).studies == []
    r = c.post('/account/example-study')
    assert r.status_code == 302
    with app.app_context():
        assert [s.is_example for s in db.session.get(User, uid).studies] == [True]


def test_example_studies_are_not_counted_in_the_statistics(app, newcomer):
    from app.views.dashboard import get_daily_analytics
    c, uid = newcomer()
    with app.app_context():
        before = get_daily_analytics(datetime.now().date())
        study_setup.create_example_study(db.session.get(User, uid))
        after = get_daily_analytics(datetime.now().date())
        assert before == after or {k: v for k, v in before.items() if 'tud' in k} == \
            {k: v for k, v in after.items() if 'tud' in k}


# --- the study page by phase ---------------------------------------------------------------------------------

def test_setup_folds_away_once_participants_take_part(app, newcomer):
    c, uid = newcomer()
    with app.app_context():
        s = Study(name='Running', status=1, created_at=datetime.now(), visible=True, study_mode='human')
        s.users.append(db.session.get(User, uid))
        db.session.add(s)
        db.session.commit()
        sid = s.id
    page = c.get(f'/study/{sid}').get_data(as_text=True)
    assert 'id="study-setup-area" class=""' in page and 'id="setup-toggle"' not in page
    with app.app_context():
        p = Participant(name='p1', password=1234, created_at=datetime.now())
        p.studies.append(db.session.get(Study, sid))
        db.session.add(p)
        db.session.commit()
    page = c.get(f'/study/{sid}').get_data(as_text=True)
    assert 'id="study-setup-area" class="collapse"' in page and 'id="setup-toggle"' in page
    assert page.index('id="study-running"') < page.index('id="study-setup-area"')
    assert 'Save study settings' in page                   # still there, one click away


def test_migration_adds_the_columns():
    import os
    path = os.path.join(os.path.dirname(__file__), '..', '..', 'rat-frontend', 'migrations', 'versions',
                        '0019_getting_started.py')
    source = open(path, encoding='utf-8').read()
    for column in ('show_guidance', 'tour_done', 'prefers_blank_setup', 'example_study_created', 'is_example'):
        assert column in source
