"""
Block A: panel links (Prolific), completion link only when really finished, archived studies closed,
target number of ratings per result, quality hints and exclusion, agreement (Krippendorff's alpha)
between participants and between an LLM task and the participants, export sheets.
"""
import json
from datetime import datetime, timedelta

import pytest

from app import db
from app.models import (Answer, Classifier, ClassifierIndicator, Option, Participant, Question, QuestionType, Result,
                        Study, User)
from app.utils import assignment as asg

from .test_assignment import make_study, new_participant, work  # noqa: F401  (fixture and helpers)

COMPLETE = 'https://app.prolific.com/submissions/complete?cc=ABC123'


def _own(app, sid):
    with app.app_context():
        s = db.session.get(Study, sid)
        s.users.append(User.query.filter_by(email='admin@example.com').first())
        db.session.commit()


def _flashes(client):
    with client.session_transaction() as s:
        return [m for _, m in s.get('_flashes', [])]


# --- panel links ------------------------------------------------------------------------------------

def test_prolific_link_creates_and_resumes_the_same_participant(app, client, make_study):
    sid = make_study(queries=1, results=2, live_link_mode=True)
    url = f'/join/{sid}?rat_screen=1280&PROLIFIC_PID=5f8a1c&STUDY_ID=s1&SESSION_ID=x9'
    r = client.get(url)
    assert r.status_code == 302 and '/assessment/' in r.location          # straight into the study
    pid = int(r.location.split('/assessment/')[1].split('/')[0])
    with app.app_context():
        p = db.session.get(Participant, pid)
        p.name = f'asg{sid}-panel'                                       # cleaned up by make_study
        db.session.commit()
        assert (p.external_id, p.external_source) == ('5f8a1c', 'prolific')
        assert json.loads(p.url_params)['SESSION_ID'] == 'x9'
    other = app.test_client()                                            # another browser, same Prolific id
    r2 = other.get(url)
    assert r2.location == r.location
    with app.app_context():
        assert db.session.query(Participant).filter_by(external_id='5f8a1c').count() == 1


def test_unfilled_placeholder_shows_the_normal_join_page(app, client, make_study):
    sid = make_study(queries=1, results=1)
    r = client.get(f'/join/{sid}?rat_screen=1280&PROLIFIC_PID={{{{%PROLIFIC_PID%}}}}')
    assert r.status_code == 200 and b'I have taken part before' in r.data


def test_archived_study_takes_no_new_answers(app, client, make_study):
    sid = make_study(queries=1, results=1)
    with app.app_context():
        p = new_participant(sid, 1)
        pid = p.id
        db.session.get(Study, sid).status = 4
        db.session.commit()
    assert b'This study has ended' in client.get(f'/join/{sid}?rat_screen=1280').data
    assert b'This study has ended' in client.get(f'/join/{sid}?rat_screen=1280&PROLIFIC_PID=abc').data
    with client.session_transaction() as s:
        s['participant_ids'] = [pid]
    from app.utils import participant_session
    with client.session_transaction() as s:
        s[participant_session.SESSION_KEY] = [pid]
    assert b'This study has ended' in client.get(f'/assessment/{pid}/{sid}').data


def test_completion_link_only_when_everything_is_done(app, client, make_study):
    sid = make_study(queries=1, results=2, live_link_mode=True, panel_completion_url=COMPLETE)
    r = client.get(f'/join/{sid}?rat_screen=1280&PROLIFIC_PID=done1')
    pid = int(r.location.split('/assessment/')[1].split('/')[0])
    with app.app_context():
        p = db.session.get(Participant, pid)
        p.name = f'asg{sid}-p1'
        db.session.commit()
    page = client.get(f'/study/{sid}/assessments/{pid}').get_data(as_text=True)
    assert COMPLETE not in page                                           # nothing assessed yet
    with app.app_context():
        work(sid, db.session.get(Participant, pid))
    page = client.get(f'/study/{sid}/assessments/{pid}').get_data(as_text=True)
    assert COMPLETE.replace('&', '&amp;') in page or COMPLETE in page
    assert 'Return to Prolific' in page and 'panel-countdown' in page


# --- ratings per result -----------------------------------------------------------------------------

def test_ratings_per_item_target_stops_assignment(app, make_study):
    sid = make_study(queries=1, results=3, group_by_query=False, ratings_per_item=2)
    with app.app_context():
        study = db.session.get(Study, sid)
        got = [work(sid, new_participant(sid, n)) for n in range(4)]
        per_item = {}
        for g in got:
            for k in g:
                per_item[k] = per_item.get(k, 0) + 1
        assert sorted(per_item.values()) == [2, 2, 2]                     # every result exactly twice
        assert [len(g) for g in got] == [3, 3, 0, 0]                      # the last ones get nothing ...
        late = db.session.query(Participant).filter_by(name=f'asg{sid}-3').first()
        assert asg.has_more(study, late) is False                         # ... and count as finished


def test_excluded_participants_do_not_count_for_the_target(app, make_study):
    sid = make_study(queries=1, results=1, group_by_query=False, ratings_per_item=1)
    with app.app_context():
        a = new_participant(sid, 1)
        work(sid, a)
        b = new_participant(sid, 2)
        assert work(sid, b) == {}                                          # target reached
        a.excluded = True
        db.session.commit()
        assert len(work(sid, b)) == 1                                      # a's rating no longer counts


# --- quality hints ----------------------------------------------------------------------------------

def _answer_all(sid, p, seconds, value):
    """Answers every item of the participant with the given value, one item every `seconds` seconds."""
    t0 = datetime(2026, 11, 1, 10, 0, 0)
    study = db.session.get(Study, sid)
    while asg.assign_next(study, p):
        pass
    items = sorted({asg.item_type_of(a)[1] for a in db.session.query(Answer).filter_by(participant_id=p.id)})
    for i, item in enumerate(items):
        for a in db.session.query(Answer).filter_by(participant_id=p.id, result_id=item):
            a.status, a.value, a.created_at = 1, value(i), t0 + timedelta(seconds=seconds * i)
    db.session.commit()


def test_quality_hints(app, make_study):
    from app.utils.quality import participant_quality
    sid = make_study(queries=1, results=10, group_by_query=False)
    with app.app_context():
        careful = [new_participant(sid, n) for n in range(3)]
        for p in careful:
            _answer_all(sid, p, 30, lambda i: 'true' if i % 2 else 'false')
        speeder = new_participant(sid, 9)
        _answer_all(sid, speeder, 3, lambda i: 'true')
        quality, study_median = participant_quality(db.session.get(Study, sid))
        assert study_median == 30.0
        assert quality[careful[0].id]['flags'] == [] and quality[careful[0].id]['seconds_per_item'] == 30.0
        assert quality[speeder.id]['flags'] == ['fast', 'same answer']
        assert quality[speeder.id]['same_answer_share'] == 1.0


def test_exclusion_on_the_participant_list(app, auth_client, make_study):
    sid = make_study(queries=1, results=2, live_link_mode=True)
    _own(app, sid)
    with app.app_context():
        pid = new_participant(sid, 1).id
    page = auth_client.get(f'/study/{sid}/participants').get_data(as_text=True)
    assert 'Time per result' in page and 'Quality hints' in page
    auth_client.post(f'/study/{sid}/participants/{pid}/exclusion', data={'action': 'exclude', 'reason': 'fast, same answer'})
    with app.app_context():
        p = db.session.get(Participant, pid)
        assert p.excluded and p.exclusion_reason == 'fast, same answer'
    assert 'Include again' in auth_client.get(f'/study/{sid}/participants').get_data(as_text=True)
    auth_client.post(f'/study/{sid}/participants/{pid}/exclusion', data={'action': 'include'})
    with app.app_context():
        assert not db.session.get(Participant, pid).excluded


# --- agreement ----------------------------------------------------------------------------------------

def test_krippendorff_alpha_matches_the_textbook():
    from app.utils.agreement import krippendorff_alpha
    N = None
    coders = [[1, 2, 3, 3, 2, 1, 4, 1, 2, N, N, N], [1, 2, 3, 3, 2, 2, 4, 1, 2, 5, N, 3],
              [N, 3, 3, 3, 2, 3, 4, 2, 2, 5, 1, N], [1, 2, 3, 3, 2, 4, 4, 1, 2, 5, 1, N]]
    units = [[v for v in unit if v is not None] for unit in zip(*coders)]
    assert krippendorff_alpha(units, 'nominal')[0] == 0.743               # Krippendorff (2011), example C
    assert krippendorff_alpha(units, 'interval')[0] == 0.849


def test_agreement_between_participants_and_with_an_llm(app, make_study):
    from app.utils.agreement import llm_agreement, question_agreement
    tasks = [{'id': 'llm_1', 'display_name': 'Stance', 'active': True,
              'prompt': 'Answer as JSON:\n{\n  "reasoning": "...",\n  "stance": "PRO"\n}'}]
    sid = make_study(queries=1, results=4, group_by_query=False, llm_classifiers_json=json.dumps(tasks))
    with app.app_context():
        study = db.session.get(Study, sid)
        # make Q1 a single choice question with the codes PRO / CONTRA
        q1 = db.session.query(Question).filter_by(study_id=sid, position=1).first()
        q1.questiontype_id = db.session.query(QuestionType).filter_by(display='true_false').first().id
        db.session.add_all([Option(question_id=q1.id, value='1', label='PRO', position=1),
                            Option(question_id=q1.id, value='0', label='CONTRA', position=2)])
        db.session.commit()
        codes = {1: '1', 2: '1', 3: '0', 4: '0'}                             # by position
        for n in range(2):                                                  # two participants agree on everything
            p = new_participant(sid, n)
            study_ = db.session.get(Study, sid)
            while asg.assign_next(study_, p):
                pass
            for a in db.session.query(Answer).filter_by(participant_id=p.id):
                a.status = 1
                a.value = codes[db.session.get(Result, a.result_id).position] if a.question_id == q1.id else 'x'
            db.session.commit()
        rows = {r['question']: r for r in question_agreement(study)}
        assert rows[q1.title]['alpha'] == 1.0 and rows[q1.title]['items'] == 4 and rows[q1.title]['percent'] == 1.0
        # the LLM agrees on 3 of 4 results
        clf = db.session.query(Classifier).filter_by(name='universal_llm').first() or Classifier(name='universal_llm', display=False)
        db.session.add(clf)
        db.session.flush()
        llm = {1: 'PRO', 2: 'PRO', 3: 'CONTRA', 4: 'PRO'}
        for r in db.session.query(Result).filter_by(study_id=sid):
            db.session.add(ClassifierIndicator(classifier_id=clf.id, result_id=r.id, indicator='LLM_Stance',
                                               value=json.dumps({'reasoning': 'r', 'stance': llm[r.position]})))
        db.session.commit()
        (row,) = llm_agreement(study)
        assert (row['task'], row['field'], row['question'], row['items'], row['percent']) == ('Stance', 'stance', q1.title, 4, 0.75)
        db.session.query(ClassifierIndicator).filter_by(indicator='LLM_Stance').delete()
        db.session.commit()


def test_analysis_page_and_export_sheets(app, auth_client, make_study):
    from app.views.export import StudyReport
    sid = make_study(queries=1, results=2, group_by_query=False, ratings_per_item=2)
    _own(app, sid)
    with app.app_context():
        work(sid, new_participant(sid, 1))
        work(sid, new_participant(sid, 2))
        report = StudyReport(db.session.get(Study, sid))
        parts = report.sheet('participants')
        assert list(parts['Finished']) == [2, 2] and 'Quality Hints' in parts.columns
        agree = report.sheet('agreement')
        assert set(agree['Comparison']) == {'Participants'}
        assert report.available()['participants'] and report.available()['agreement']
    page = auth_client.get(f'/{sid}/analysis').get_data(as_text=True)
    assert 'Agreement between raters' in page and 'have\n          the target of 2 ratings' in page or 'the target of 2 ratings' in page


# --- settings ------------------------------------------------------------------------------------------

def test_panel_link_and_target_are_saved(app, auth_client, make_study):
    sid = make_study(queries=1, results=1)
    _own(app, sid)
    auth_client.post(f'/study/{sid}/update_settings', data={'study_mode': 'human', 'sections_sent': 'design',
                                                             'panel_completion_url': 'not a link', 'ratings_per_item': '3'})
    assert 'starting with https:// or http://' in ' '.join(_flashes(auth_client))
    with app.app_context():
        s = db.session.get(Study, sid)
        assert s.panel_completion_url is None and s.ratings_per_item == 3
    auth_client.post(f'/study/{sid}/update_settings', data={'study_mode': 'human', 'sections_sent': 'design',
                                                             'panel_completion_url': COMPLETE, 'ratings_per_item': ''})
    with app.app_context():
        s = db.session.get(Study, sid)
        assert s.panel_completion_url == COMPLETE and s.ratings_per_item is None
    page = auth_client.get(f'/study/{sid}').get_data(as_text=True)
    assert 'PROLIFIC_PID={{%PROLIFIC_PID%}}' in page


def test_llm_answers_cut_off_at_the_limit_are_counted(app, auth_client, make_study):
    # local test 2026-12-09: answers ran into "Max. answer length (tokens)" and were asked again; this was only
    # written to the backend log. The study page now counts them at the task (only for the limit set now).
    from app.views.study import llm_cut_offs
    tasks = [{'id': 'llm_1', 'display_name': 'Stance', 'active': True, 'max_tokens': 250, 'prompt': 'p'}]
    sid = make_study(queries=1, results=4, group_by_query=False, llm_classifiers_json=json.dumps(tasks))
    _own(app, sid)
    with app.app_context():
        clf = db.session.query(Classifier).filter_by(name='universal_llm').first() or Classifier(name='universal_llm', display=False)
        db.session.add(clf)
        db.session.flush()
        limits = {1: 250, 2: 250, 3: None, 4: 150}          # 4: cut off under an older, smaller limit
        for r in db.session.query(Result).filter_by(study_id=sid):
            db.session.add(ClassifierIndicator(classifier_id=clf.id, result_id=r.id, study_id=sid,
                                               indicator='LLM_Stance', value='{"stance": "PRO"}',
                                               cut_off_at=limits[r.position]))
        db.session.commit()
        assert llm_cut_offs(db.session.get(Study, sid)) == {'LLM_Stance': {'answers': 4, 'cut_off': {'250': 2, '150': 1}}}
    page = auth_client.get(f'/study/{sid}').get_data(as_text=True)
    assert 'const llmCutOffs = {"LLM_Stance": {"answers": 4, "cut_off": {' in page
    assert "parseInt(at, 10) >= limit" in page and 'were cut off at ${limit} tokens' in page
    with app.app_context():
        db.session.query(ClassifierIndicator).filter_by(indicator='LLM_Stance').delete()
        db.session.commit()
