"""
Logic fixes on the researcher and participant side:
- saving the study settings keeps what is saved in sections the chosen scenario hides
- LLM tasks: an unreadable configuration changes nothing and says so; deleting or renaming a task
  removes its results in THIS study only
- readable messages when the settings form has errors
- deleting a search query really checks its results
- participants joining at the same time get different names; old duplicates can still log in
- assessment: sliders count only once moved, text answers are optional (server side)
"""
import json
from datetime import datetime

import pytest

from app import db
from app.models import (Answer, Classifier, ClassifierIndicator, Participant, Query, RangeStudy, Result, Scraper,
                        Study, User)


def _flashes(client):
    with client.session_transaction() as s:
        return [m for _, m in s.get('_flashes', [])]


@pytest.fixture
def owned_study(app):
    ids = []

    def make(**fields):
        with app.app_context():
            s = Study(name='Logic', status=1, created_at=datetime.now(), visible=True, live_link_mode=False, **fields)
            s.users.append(User.query.filter_by(email='admin@example.com').first())
            db.session.add(s)
            db.session.commit()
            ids.append(s.id)
            return s.id
    yield make
    with app.app_context():
        for sid in ids:
            db.session.query(RangeStudy).filter_by(study=sid).delete()
            for model in (Result, Scraper, Query):
                db.session.query(model).filter_by(study_id=sid).delete()
            s = db.session.get(Study, sid)
            if s:
                s.classifier = []
                s.users = []
                db.session.delete(s)
        db.session.commit()


@pytest.fixture
def llm_classifier(app):
    with app.app_context():
        c = Classifier.query.filter_by(name='universal_llm').first()
        if not c:
            c = Classifier(name='universal_llm', display_name='LLM', display=False)
            db.session.add(c)
            db.session.commit()
        return c.id


TASKS = [{'id': 'llm_a', 'display_name': 'Stance', 'base_url': 'http://x/v1', 'model': 'm', 'prompt': 'p',
          'api_key': 'gAAAAAencrypted-key-a'}]


def _save(client, sid, **form):
    data = {'study_mode': form.pop('study_mode', 'hybrid')}
    data.update(form)
    return client.post(f'/study/{sid}/update_settings', data=data)


# --- hidden sections keep their saved values -----------------------------------------------------

def test_switching_to_classification_keeps_the_participant_settings(app, auth_client, owned_study):
    sid = owned_study(pre_survey_json='[{"id": "age"}]', post_survey_json='[{"id": "end"}]',
                      participant_description='Welcome!', completion_text='Thanks', task='Rate')
    with app.app_context():
        db.session.add(RangeStudy(study=sid, range_start=1, range_end=5))
        db.session.commit()
    # classification scenario: only the classifier section is sent
    _save(auth_client, sid, study_mode='classification', sections_sent='classifiers')
    with app.app_context():
        s = db.session.get(Study, sid)
        assert (s.pre_survey_json, s.post_survey_json, s.participant_description, s.completion_text, s.task) == \
            ('[{"id": "age"}]', '[{"id": "end"}]', 'Welcome!', 'Thanks', 'Rate')
        assert db.session.query(RangeStudy).filter_by(study=sid).count() == 1
        assert s.study_mode == 'classification'


def test_switching_to_human_keeps_llm_tasks_but_stops_classifiers(app, auth_client, owned_study, llm_classifier):
    sid = owned_study(llm_classifiers_json=json.dumps(TASKS))
    with app.app_context():
        s = db.session.get(Study, sid)
        s.classifier = [db.session.get(Classifier, llm_classifier)]
        db.session.commit()
    _save(auth_client, sid, study_mode='human', sections_sent='design')
    assert 'Study settings updated successfully.' in _flashes(auth_client)
    with app.app_context():
        s = db.session.get(Study, sid)
        assert json.loads(s.llm_classifiers_json)[0]['api_key'] == 'gAAAAAencrypted-key-a'
        assert s.classifier == []                                   # nothing runs in a human-only study
    # back to hybrid: the tasks come back into effect
    _save(auth_client, sid, study_mode='hybrid', sections_sent=['design', 'classifiers'],
          llm_classifiers_json=json.dumps([dict(TASKS[0], api_key='PLACEHOLDER_EXISTING_KEY')]))
    with app.app_context():
        s = db.session.get(Study, sid)
        assert [c.name for c in s.classifier] == ['universal_llm']
        assert json.loads(s.llm_classifiers_json)[0]['api_key'] == 'gAAAAAencrypted-key-a'


def test_unreadable_llm_configuration_changes_nothing(app, auth_client, owned_study, llm_classifier):
    sid = owned_study(llm_classifiers_json=json.dumps(TASKS))
    with app.app_context():
        s = db.session.get(Study, sid)
        s.classifier = [db.session.get(Classifier, llm_classifier)]
        db.session.commit()
    _save(auth_client, sid, sections_sent=['design', 'classifiers'], llm_classifiers_json='[{broken')
    msg = ' '.join(_flashes(auth_client))
    assert 'LLM analysis tasks were not changed' in msg and 'updated successfully' not in msg
    with app.app_context():
        s = db.session.get(Study, sid)
        assert json.loads(s.llm_classifiers_json) == TASKS
        assert [c.name for c in s.classifier] == ['universal_llm']


def test_deleted_or_renamed_llm_task_removes_results_of_this_study_only(app, auth_client, owned_study, llm_classifier):
    a = owned_study(llm_classifiers_json=json.dumps(TASKS + [dict(TASKS[0], id='llm_b', display_name='Tone')]))
    b = owned_study(llm_classifiers_json=json.dumps(TASKS))
    with app.app_context():
        q_a, q_b = Query(query='x', study_id=a), Query(query='y', study_id=b)
        db.session.add_all([q_a, q_b])
        db.session.flush()
        r_a = Result(study_id=a, query_id=q_a.id, position=1, url='https://a.org')
        r_b = Result(study_id=b, query_id=q_b.id, position=1, url='https://b.org')
        db.session.add_all([r_a, r_b])
        db.session.flush()
        for rid in (r_a.id, r_b.id):
            for name in ('LLM_Stance', 'LLM_Tone'):
                db.session.add(ClassifierIndicator(classifier_id=llm_classifier, result_id=rid, indicator=name, value='{}'))
        db.session.commit()
        ra, rb = r_a.id, r_b.id
    # in study A: "Stance" deleted, "Tone" renamed to "Tonality"
    _save(auth_client, a, sections_sent=['design', 'classifiers'],
          llm_classifiers_json=json.dumps([dict(TASKS[0], id='llm_b', display_name='Tonality', api_key='')]))
    with app.app_context():
        left_a = {i.indicator for i in db.session.query(ClassifierIndicator).filter_by(result_id=ra)}
        left_b = {i.indicator for i in db.session.query(ClassifierIndicator).filter_by(result_id=rb)}
        assert left_a == set()
        assert left_b == {'LLM_Stance', 'LLM_Tone'}                  # the other study is untouched
        db.session.query(ClassifierIndicator).filter(ClassifierIndicator.result_id.in_([ra, rb])).delete(synchronize_session=False)
        db.session.commit()


def test_form_errors_name_the_field(app, auth_client, owned_study):
    sid = owned_study()
    _save(auth_client, sid, sections_sent=['design', 'classifiers'], max_results_per_participant='-3')
    msg = ' '.join(_flashes(auth_client))
    assert 'Settings not saved. Please correct: Max results per participant:' in msg


# --- deleting a search query -----------------------------------------------------------------------

def test_query_with_results_is_not_deleted(app, auth_client, owned_study):
    sid = owned_study()
    with app.app_context():
        q = Query(query='with results', study_id=sid, created_at=datetime.now())
        empty = Query(query='empty', study_id=sid, created_at=datetime.now())
        db.session.add_all([q, empty])
        db.session.flush()
        db.session.add(Result(study_id=sid, query_id=q.id, position=1, url='https://x.org'))
        db.session.add(Scraper(study_id=sid, query_id=empty.id))
        db.session.commit()
        qid, eid = q.id, empty.id
    r = auth_client.post(f'/study/{sid}/query/{qid}/delete') if False else None
    from app.views import query as qv
    rule = next(r for r in app.url_map.iter_rules() if r.endpoint == 'delete_query')
    for query_id in (qid, eid):
        url = rule.rule.replace('<study_id>', str(sid)).replace('<id>', str(query_id)).replace('<int:id>', str(query_id)) \
            .replace('<query_id>', str(query_id)).replace('<int:query_id>', str(query_id)).replace('<int:study_id>', str(sid))
        auth_client.post(url) if 'POST' in rule.methods else auth_client.get(url)
    msg = ' '.join(_flashes(auth_client))
    assert 'cannot be deleted: 1 result(s) were already collected' in msg
    with app.app_context():
        assert db.session.get(Query, qid) is not None
        assert db.session.get(Query, eid) is None
        assert db.session.query(Scraper).filter_by(query_id=eid).count() == 0


# --- participants ----------------------------------------------------------------------------------

def test_joining_participants_get_their_own_names(app, client, owned_study, open_studies):
    sid = owned_study()
    ids = []
    for _ in range(3):
        r = client.post(f'/join/{sid}', data={'new': 'y'})
        ids.append(int(r.location.rstrip('/').rsplit('/', 1)[1]))
    with app.app_context():
        names = [db.session.get(Participant, i).name for i in ids]
        assert names == [f'user{i}' for i in ids] and len(set(names)) == 3
        for i in ids:
            p = db.session.get(Participant, i)
            p.studies.clear()
            db.session.delete(p)
        db.session.commit()


def test_duplicate_names_from_old_data_can_still_log_in(app, client, owned_study):
    sid = owned_study()
    with app.app_context():
        study = db.session.get(Study, sid)
        a = Participant(name='user77', password=1111, created_at=datetime.now())
        b = Participant(name='user77', password=2222, created_at=datetime.now())
        a.studies.append(study)
        b.studies.append(study)
        db.session.add_all([a, b])
        db.session.commit()
        ids = (a.id, b.id)
    r = client.post(f'/returning/{sid}', data={'username': 'user77', 'password': '2222'})
    assert r.status_code == 302 and r.location.rstrip('/').endswith(f'/{ids[1]}')     # the one whose code fits
    with app.app_context():
        for i in ids:
            p = db.session.get(Participant, i)
            p.studies.clear()
            db.session.delete(p)
        db.session.commit()


# --- assessment answers ----------------------------------------------------------------------------

def test_assessment_template_slider_and_text_rules():
    import os
    base = os.path.join(os.path.dirname(__file__), '..', '..', 'rat-frontend', 'app')
    tpl = open(os.path.join(base, 'templates', 'assessments', 'assessment.html'), encoding='utf-8').read()
    view = open(os.path.join(base, 'views', 'assessment.py'), encoding='utf-8').read()
    assert 'rat-slider-untouched' in tpl and "Move the slider to answer" in tpl
    assert "questionIsValid = true;                       // text answers are optional" in tpl
    assert "hidden && hidden.value !== ''" in tpl
    # server: everything except text must be answered (sliders included)
    assert "display not in ['short_text', 'long_text'] and not submitted_values.get(answer.question_id)" in view


# --- performance package ---------------------------------------------------------------------------

def test_progress_endpoint_numbers(app, auth_client, owned_study, llm_classifier):
    from app.models import ResultImage
    sid = owned_study(llm_classifiers_json=json.dumps([dict(TASKS[0], target_type='image')]))
    with app.app_context():
        s = db.session.get(Study, sid)
        s.classifier = [db.session.get(Classifier, llm_classifier)]
        q = Query(query='q', study_id=sid)
        db.session.add(q)
        db.session.flush()
        db.session.add_all([ResultImage(study_id=sid, query_id=q.id, image_url='https://i/1', progress=1, counter=1),
                            ResultImage(study_id=sid, query_id=q.id, image_url='https://i/2', progress=-1, counter=3)])
        db.session.commit()
    data = auth_client.get(f'/study/{sid}/progress').get_json()
    assert data['results_image'] == 2 and data['failed_scrape_count'] == 1
    assert data['clf_progress_percent'] == 50          # the image that failed for good counts as done (before: never)
    with app.app_context():
        db.session.query(ResultImage).filter_by(study_id=sid).delete()
        db.session.get(Study, sid).llm_classifiers_json = '{broken'
        db.session.commit()
    assert auth_client.get(f'/study/{sid}/progress').status_code == 200


def test_study_page_stops_polling_when_done(app, auth_client, owned_study):
    sid = owned_study()
    page = auth_client.get(f'/study/{sid}').get_data(as_text=True)
    assert "clearInterval(progressTimer)" in page and "if (document.hidden) return;" in page
    assert "'X-Requested-With': 'XMLHttpRequest'" in page        # export notices are not used up by the poll


def test_delete_question_shows_consequences_and_deletes_in_bulk(app, auth_client, owned_study):
    from app.models import Option, Question, QuestionType
    sid = owned_study()
    with app.app_context():
        qt = QuestionType.query.filter_by(display='true_false').first()
        question = Question(title='Relevant?', position=1, study_id=sid, questiontype_id=qt.id)
        db.session.add(question)
        db.session.flush()
        db.session.add(Option(question_id=question.id, value='1', label='yes'))
        p = Participant(name='qdel', password=1234, created_at=datetime.now())
        db.session.add(p)
        db.session.flush()
        for _ in range(3):
            db.session.add(Answer(study_id=sid, question_id=question.id, participant_id=p.id, status=1, value='1'))
        db.session.commit()
        qid, pid = question.id, p.id
    page = auth_client.get(f'/question/{qid}/delete').get_data(as_text=True) if False else None
    rule = next(r.rule for r in app.url_map.iter_rules() if r.endpoint == 'delete_question')
    url = rule.replace('<id>', str(qid)).replace('<int:id>', str(qid))
    page = auth_client.get(url).get_data(as_text=True)
    assert '3 answer(s) from 1 participant(s)' in page and 'cannot be undone' in page
    auth_client.post(url, data={'submit': 'y'})
    with app.app_context():
        assert db.session.get(Question, qid) is None
        assert db.session.query(Answer).filter_by(question_id=qid).count() == 0
        assert db.session.query(Option).filter_by(question_id=qid).count() == 0
        db.session.delete(db.session.get(Participant, pid))
        db.session.commit()


def test_only_one_dashboard_route(app, auth_client):
    rules = [r.endpoint for r in app.url_map.iter_rules() if r.rule == '/dashboard']
    assert rules == ['dashboard']
    r = auth_client.get('/query_sampler/studies')
    assert r.status_code == 302 and r.location.endswith('/dashboard')
