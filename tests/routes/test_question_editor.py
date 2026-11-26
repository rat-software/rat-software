"""
One question editor for the main questions, the pre- and the post-survey (app/utils/questions.py, views/question.py).
Storage stays as it was: main questions in question/option (single choice as true_false, slider settings as options
start/stop/step/start_text/stop_text), surveys as JSON. Answered questions keep their type and values; deleting them
needs a confirmation. Main questions: text optional, everything else required on the assessment page.
"""
import io
import json

import pytest

from app import db
from app.models import Answer, Option, Participant, Question, Study, User

from .test_assignment import make_study  # noqa: F401  (fixture)

MAIN = [
    {'id': 'q_new_1', 'title': 'How relevant is the result?', 'type': 'likert_scale',
     'options': [{'value': str(i), 'label': f'L{i}'} for i in range(1, 6)]},
    {'id': 'q_new_2', 'title': 'Which topics?', 'type': 'multiple_choice',
     'options': [{'value': 'a', 'label': 'Politics'}, {'value': 'b', 'label': 'Sports'}, {'value': 'c', 'label': 'Science'}]},
    {'id': 'q_new_3', 'title': 'Trust', 'type': 'scale_number', 'min': '0', 'max': '10', 'step': '1',
     'min_label': 'None', 'max_label': 'Full'},
    {'id': 'q_new_4', 'title': 'Is it an ad?', 'type': 'single_choice',
     'options': [{'value': '1', 'label': 'Yes'}, {'value': '0', 'label': 'No'}]},
    {'id': 'q_new_5', 'title': 'Comments', 'type': 'long_text'},
]


def _own(app, sid):
    with app.app_context():
        s = db.session.get(Study, sid)
        s.users.append(User.query.filter_by(email='admin@example.com').first())
        db.session.commit()


@pytest.fixture
def sid(app, make_study):
    sid = make_study(queries=1, results=2, group_by_query=False, live_link_mode=True)
    _own(app, sid)
    return sid


def _save(client, sid, kind, questions, **extra):
    return client.post(f'/study/{sid}/question-set/{kind}', json={'questions': questions, **extra})


def _load(client, sid, kind):
    return client.get(f'/study/{sid}/question-set/{kind}').get_json()


def test_main_questions_are_stored_as_before(app, auth_client, sid):
    r = _save(auth_client, sid, 'main', MAIN)
    assert r.status_code == 200, r.get_json()
    with app.app_context():
        rows = sorted(db.session.query(Question).filter_by(study_id=sid), key=lambda q: q.position)
        assert [q.title for q in rows] == [q['title'] for q in MAIN]                # the two old ones are gone
        assert [q.position for q in rows] == [1, 2, 3, 4, 5]
        assert [q.questiontype.display for q in rows] == ['likert_scale', 'multiple_choice', 'scale_number',
                                                           'true_false', 'long_text']
        opts = lambda q: [(o.value, o.label) for o in sorted(q.options, key=lambda o: o.position)]
        assert opts(rows[0])[0] == ('1', 'L1') and len(opts(rows[0])) == 5
        assert dict((l, v) for v, l in opts(rows[2])) == {'start': '0', 'stop': '10', 'step': '1',
                                                          'start_text': 'None', 'stop_text': 'Full'}
        assert opts(rows[3]) == [('1', 'Yes'), ('0', 'No')] and opts(rows[4]) == []
    data = _load(auth_client, sid, 'main')
    assert [q['type'] for q in data['questions']] == [q['type'] for q in MAIN]
    assert [q['mandatory'] for q in data['questions']] == [True, True, True, True, False]   # text is optional
    assert data['questions'][2]['max_label'] == 'Full' and data['answered'] == {} and data['started'] is False


def test_reorder_and_edit_keep_the_rows(app, auth_client, sid):
    saved = _save(auth_client, sid, 'main', MAIN).get_json()['questions']
    ids = [q['id'] for q in saved]
    with app.app_context():
        option_ids = sorted(o.id for o in db.session.get(Question, int(ids[0])).options)
    saved[0]['title'] = 'Relevance'
    saved[0]['options'][0]['label'] = 'Not at all'
    again = _save(auth_client, sid, 'main', [saved[1], saved[0]] + saved[2:]).get_json()['questions']
    assert [q['id'] for q in again] == [ids[1], ids[0]] + ids[2:]                  # same database rows
    with app.app_context():
        q = db.session.get(Question, int(ids[0]))
        assert (q.title, q.position) == ('Relevance', 2)
        assert sorted(o.id for o in q.options) == option_ids                       # options matched by value
        assert {o.value: o.label for o in q.options}['1'] == 'Not at all'


def _answer(app, sid, question_id, value):
    with app.app_context():
        p = Participant(name=f'asg{sid}-x', password=1)
        p.studies.append(db.session.get(Study, sid))
        db.session.add(p)
        db.session.flush()
        db.session.add(Answer(study_id=sid, question_id=int(question_id), participant_id=p.id, status=1, value=value))
        db.session.commit()


def test_answered_questions_keep_type_and_values(app, auth_client, sid):
    saved = _save(auth_client, sid, 'main', MAIN).get_json()['questions']
    _answer(app, sid, saved[0]['id'], '3')
    data = _load(auth_client, sid, 'main')
    assert data['answered'] == {saved[0]['id']: 1} and data['started'] is True

    changed = json.loads(json.dumps(saved))
    changed[0]['options'][2]['value'] = '33'
    r = _save(auth_client, sid, 'main', changed)
    assert r.status_code == 400 and 'already has answers' in r.get_json()['error']
    changed = json.loads(json.dumps(saved))
    changed[0]['type'] = 'single_choice'
    assert _save(auth_client, sid, 'main', changed).status_code == 400

    labels = json.loads(json.dumps(saved))
    labels[0]['options'][2]['label'] = 'Neutral'
    labels[0]['options'].reverse()                                                 # order may change
    assert _save(auth_client, sid, 'main', labels).status_code == 200

    r = _save(auth_client, sid, 'main', saved[1:])
    assert r.status_code == 400 and 'Confirm deleting' in r.get_json()['error']
    assert _save(auth_client, sid, 'main', saved[1:], delete_answered=True).status_code == 200
    with app.app_context():
        assert db.session.get(Question, int(saved[0]['id'])) is None
        assert db.session.query(Answer).filter_by(question_id=int(saved[0]['id'])).count() == 0
        assert db.session.query(Option).filter_by(question_id=int(saved[0]['id'])).count() == 0


@pytest.mark.parametrize('bad, reason', [
    ({'title': 'x', 'type': 'heading'}, 'only possible in the surveys'),
    ({'title': 'x', 'type': 'likert_scale', 'options': [{'value': '1', 'label': 'a'}]}, 'at least two'),
    ({'title': 'x', 'type': 'likert_scale', 'options': [{'value': '1', 'label': 'a'}, {'value': '1', 'label': 'b'}]},
     'same value'),
    ({'title': 'x', 'type': 'multiple_choice', 'options': [{'value': '1,2', 'label': 'a'}, {'value': '3', 'label': 'b'}]},
     'commas'),
    ({'title': 'x', 'type': 'scale_number', 'min': '5', 'max': '1', 'step': '1'}, 'larger than the start'),
    ({'title': '', 'type': 'short_text'}, 'has no text'),
    ({'title': 'x', 'type': 'video'}, 'unknown type'),
])
def test_invalid_questions_are_refused(app, auth_client, sid, bad, reason):
    r = _save(auth_client, sid, 'main', [bad])
    assert r.status_code == 400 and reason in r.get_json()['error']
    with app.app_context():
        assert db.session.query(Question).filter_by(study_id=sid).count() == 2       # nothing changed


def test_foreign_question_ids_are_refused(app, auth_client, sid, make_study):
    other = make_study(queries=1, results=1)
    with app.app_context():
        foreign = db.session.query(Question).filter_by(study_id=other).first().id
    r = _save(auth_client, sid, 'main', [{'id': str(foreign), 'title': 'x', 'type': 'short_text'}])
    assert r.status_code == 400 and 'another study' in r.get_json()['error']


def test_participants_answer_editor_questions_and_the_export_shows_labels(app, client, auth_client, sid):
    _save(auth_client, sid, 'main', MAIN)
    r = client.post(f'/join/{sid}', data={'new': 'y'})
    pid = int(r.location.rstrip('/').rsplit('/', 1)[1])
    with app.app_context():
        db.session.get(Participant, pid).name = f'asg{sid}-route'
        db.session.commit()
    page = client.get(f'/assessment/{pid}/{sid}', follow_redirects=True).get_data(as_text=True)
    assert 'How relevant is the result?' in page and 'L5' in page and 'Politics' in page
    assert page.count('(optional)') == 1                                           # only the text question
    with app.app_context():
        q = {x.title: x.id for x in db.session.query(Question).filter_by(study_id=sid)}
    answers = {f'question_{q["How relevant is the result?"]}': '4', f'question_{q["Trust"]}': '7',
               f'question_{q["Is it an ad?"]}': '0', f'question_{q["Comments"]}': 'fine'}
    # required: without the multiple choice answer nothing is saved
    r = client.post(f'/assessment/{pid}/{sid}', data=answers | {'submit': '1'})
    assert r.status_code == 200
    with app.app_context():
        assert db.session.query(Answer).filter_by(participant_id=pid, status=1).count() == 0
    from werkzeug.datastructures import MultiDict
    data = MultiDict(list(answers.items()) + [(f'question_{q["Which topics?"]}', 'a'),
                                              (f'question_{q["Which topics?"]}', 'c'), ('submit', '1')])
    r = client.post(f'/assessment/{pid}/{sid}', data=data)
    assert r.status_code == 302
    with app.app_context():
        stored = {a.question.title: a.value for a in db.session.query(Answer).filter_by(participant_id=pid, status=1)}
        assert stored == {'How relevant is the result?': '4', 'Which topics?': 'a,c', 'Trust': '7',
                          'Is it an ad?': '0', 'Comments': 'fine'}
        from app.views.export import StudyReport
        df = StudyReport(db.session.get(Study, sid)).assessments()
        done = df[df['Status Code'] == 1].set_index('Question')
        assert done.loc['How relevant is the result?', 'Answer'] == 'L4'
        assert done.loc['How relevant is the result?', 'Answer Value'] == '4'
        assert done.loc['Which topics?', 'Answer'] == 'Politics, Science'
        assert done.loc['Which topics?', 'Answer Value'] == 'a,c'
        assert done.loc['Is it an ad?', 'Answer'] == 'No'
        assert (done.loc['Trust', 'Answer'], done.loc['Comments', 'Answer']) == ('7', 'fine')


# --- surveys ----------------------------------------------------------------------------------------------

def test_survey_questions_get_the_same_rules(app, auth_client, sid):
    survey = [{'title': 'About you', 'type': 'heading'},
              {'title': 'Age', 'type': 'short_text'},
              {'title': 'Search daily?', 'type': 'single_choice',
               'options': [{'value': '1', 'label': 'Yes'}, {'value': '0', 'label': 'No'}]}]
    saved = _save(auth_client, sid, 'pre', survey).get_json()['questions']
    assert [q.get('mandatory') for q in saved] == [None, False, True]             # default: text optional
    assert all(q['id'] for q in saved)
    with app.app_context():
        assert json.loads(db.session.get(Study, sid).pre_survey_json)[2]['options'][1]['label'] == 'No'
        p = Participant(name=f'asg{sid}-s', password=1)
        p.studies.append(db.session.get(Study, sid))
        p.pre_survey_answers = json.dumps({str(sid): {saved[2]['id']: '1'}})
        db.session.add(p)
        db.session.commit()
    assert _load(auth_client, sid, 'pre')['answered'] == {saved[2]['id']: 1}
    changed = json.loads(json.dumps(saved))
    changed[2]['options'][0]['value'] = '2'
    assert _save(auth_client, sid, 'pre', changed).status_code == 400
    assert _save(auth_client, sid, 'pre', saved[:2]).status_code == 400
    assert _save(auth_client, sid, 'pre', saved[:2], delete_answered=True).status_code == 200


def test_settings_form_no_longer_overwrites_the_surveys(app, auth_client, sid):
    _save(auth_client, sid, 'post', [{'title': 'Thanks?', 'type': 'long_text'}])
    auth_client.post(f'/study/{sid}/update_settings', data={'study_mode': 'human', 'sections_sent': 'design'})
    with app.app_context():
        assert 'Thanks?' in (db.session.get(Study, sid).post_survey_json or '')


# --- import and export ------------------------------------------------------------------------------------

def test_export_and_import_in_the_shared_format(app, auth_client, sid):
    _save(auth_client, sid, 'main', MAIN)
    r = auth_client.get(f'/study/{sid}/question-set/main/export')
    assert r.headers['Content-Disposition'].startswith('attachment')
    exported = json.loads(r.get_data(as_text=True))
    assert [q['type'] for q in exported] == [q['type'] for q in MAIN] and 'id' not in exported[0]
    assert json.loads(auth_client.get(f'/study/{sid}/questions/export').get_data(as_text=True)) == exported
    # the same file works for a survey (headings and switches allowed there) and back again
    r = auth_client.post(f'/study/{sid}/question-set/post/import', json={'data': exported})
    assert r.status_code == 200 and len(r.get_json()['questions']) == 5
    survey = r.get_json()['questions'] + [{'title': 'Section', 'type': 'heading'}]
    r = auth_client.post(f'/study/{sid}/question-set/main/import', json={'data': survey})
    assert [q['type'] for q in r.get_json()['questions']] == [q['type'] for q in MAIN]   # heading left out


def test_old_main_question_export_still_imports(app, auth_client, sid):
    old = [{'title': 'Relevant?', 'type_display': 'true_false', 'position': 1, 'ranges': [],
            'options': [{'label': 'No', 'value': '0', 'position': 2}, {'label': 'Yes', 'value': '1', 'position': 1}]},
           {'title': 'Score', 'type_display': 'scale_number', 'position': 2, 'ranges': [],
            'options': [{'label': 'start', 'value': '1', 'position': 1}, {'label': 'stop', 'value': '9', 'position': 2},
                        {'label': 'step', 'value': '1', 'position': 3}, {'label': 'stop_text', 'value': 'High', 'position': 5}]}]
    r = auth_client.post(f'/study/{sid}/question-set/main/import', json={'data': old})
    q = r.get_json()['questions']
    assert q[0]['type'] == 'single_choice' and q[0]['options'] == [{'value': '1', 'label': 'Yes'}, {'value': '0', 'label': 'No'}]
    assert (q[1]['min'], q[1]['max'], q[1]['max_label']) == ('1', '9', 'High')
    # the import page (fallback) adds them to the study
    r = auth_client.post(f'/study/{sid}/questions/import',
                         data={'file': (io.BytesIO(json.dumps(old).encode()), 'q.json')}, content_type='multipart/form-data')
    assert r.status_code == 302
    with app.app_context():
        titles = [x.title for x in sorted(db.session.query(Question).filter_by(study_id=sid), key=lambda x: x.position)]
        assert titles == ['Q1', 'Q2', 'Relevant?', 'Score']


def test_unknown_set(auth_client, sid):
    assert auth_client.get(f'/study/{sid}/question-set/middle').status_code == 404


def test_unchanged_older_questions_do_not_block_saving(app, auth_client, sid):
    # make_study's questions are single choice without options (possible in older studies)
    old = _load(auth_client, sid, 'main')['questions']
    assert old[0]['options'] == []
    r = _save(auth_client, sid, 'main', old + [{'title': 'New', 'type': 'short_text'}])
    assert r.status_code == 200 and len(r.get_json()['questions']) == 3
    old[0]['options'] = [{'value': '1', 'label': 'Yes'}]                          # changed: checked again
    assert _save(auth_client, sid, 'main', old).status_code == 400


# --- older studies ----------------------------------------------------------------------------------------
# Formats written by earlier RAT versions: survey ids by position (q_pre_0), option values as numbers, answer
# options without label, rating scales without layout, sliders without step; a stored survey that is broken.

OLD_SURVEY = [
    {'id': 'q_pre_0', 'title': 'Age', 'type': 'single_choice', 'mandatory': True,
     'options': [{'value': 1, 'label': 'Under 30'}, {'value': 2, 'label': ''}]},
    {'id': 'q_pre_1', 'title': 'Agree?', 'type': 'likert_scale', 'mandatory': True,
     'options': [{'value': 1, 'label': 'No'}, {'value': 5, 'label': 'Yes'}]},
    {'id': 'q_pre_2', 'title': 'Score', 'type': 'scale_number', 'mandatory': True, 'min': 0, 'max': 10, 'step': 1},
    {'id': 'q_pre_3', 'title': 'Section', 'type': 'heading', 'mandatory': True},
]


def _set_survey(app, sid, raw):
    with app.app_context():
        db.session.get(Study, sid).pre_survey_json = raw
        db.session.commit()


def test_old_survey_opens_and_saves_unchanged(app, auth_client, sid):
    _set_survey(app, sid, json.dumps(OLD_SURVEY))
    with app.app_context():                                                       # someone answered q_pre_0
        p = Participant(name=f'asg{sid}-old', password=1)
        p.studies.append(db.session.get(Study, sid))
        p.pre_survey_answers = json.dumps({str(sid): {'q_pre_0': '2', 'q_pre_2': '7'}})
        db.session.add(p)
        db.session.commit()
    data = _load(auth_client, sid, 'pre')
    assert [q['id'] for q in data['questions']] == ['q_pre_0', 'q_pre_1', 'q_pre_2', 'q_pre_3']
    assert data['answered'] == {'q_pre_0': 1, 'q_pre_2': 1}
    r = _save(auth_client, sid, 'pre', data['questions'])                        # the option without label stays
    assert r.status_code == 200, r.get_json()
    saved = {q['id']: q for q in r.get_json()['questions']}
    assert saved['q_pre_0']['options'] == [{'value': '1', 'label': 'Under 30'}, {'value': '2', 'label': ''}]
    assert (saved['q_pre_2']['min'], saved['q_pre_2']['max']) == ('0', '10') and 'mandatory' not in saved['q_pre_3']
    # answers stay with their question: same ids, and the survey page still finds the stored values
    page = auth_client.get(f'/study/{sid}/preview/survey/pre').get_data(as_text=True)
    assert 'name="q_pre_0"' in page and 'value="2"' in page
    # answered: the value of an option still cannot change
    changed = json.loads(json.dumps(r.get_json()['questions']))
    changed[0]['options'][1]['value'] = '3'
    assert _save(auth_client, sid, 'pre', changed).status_code == 400


def test_broken_stored_survey_is_not_overwritten(app, auth_client, sid):
    _set_survey(app, sid, '[{"id": "q_pre_0", "title": "Age"')                  # cut off
    r = auth_client.get(f'/study/{sid}/question-set/pre')
    assert r.status_code == 409 and 'cannot be read' in r.get_json()['error']
    r = _save(auth_client, sid, 'pre', [{'title': 'New', 'type': 'short_text'}])
    assert r.status_code == 400 and 'cannot be read' in r.get_json()['error']
    with app.app_context():
        assert db.session.get(Study, sid).pre_survey_json == '[{"id": "q_pre_0", "title": "Age"'
    assert auth_client.get(f'/study/{sid}/question-set/pre/export').status_code == 409


def test_old_slider_without_step_saves_unchanged(app, auth_client, sid):
    with app.app_context():
        from app.models import QuestionType
        q = Question(title='Old slider', position=3, study_id=sid,
                     questiontype=db.session.query(QuestionType).filter_by(display='scale_number').first())
        db.session.add(q)
        db.session.flush()
        db.session.add_all([Option(question_id=q.id, label='start', value='1', position=1),
                            Option(question_id=q.id, label='stop', value='100', position=2)])
        db.session.commit()
        qid = q.id
    _answer(app, sid, qid, '40')
    data = _load(auth_client, sid, 'main')
    old = [x for x in data['questions'] if x['id'] == str(qid)][0]
    assert (old['min'], old['max'], old['step']) == ('1', '100', '')
    assert _save(auth_client, sid, 'main', data['questions']).status_code == 200
    with app.app_context():
        assert sorted((o.label, o.value) for o in db.session.get(Question, qid).options) == [('start', '1'), ('stop', '100')]
