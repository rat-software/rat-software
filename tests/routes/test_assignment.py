"""
Assignment of items to participants (app/utils/assignment.py), simulated with whole studies:
one rule for assignment and check (no items that are assigned and then dropped, no redirect loop),
limits per participant, even distribution over queries and items, drop-outs do not block queries,
duplicates take over earlier answers.
"""
from datetime import datetime, timedelta

import pytest

from app import db
from app.models import (Answer, Participant, Query, Question, QuestionType, Result, ResultAi, ResultSource, Serp,
                        Study)
from app.utils import assignment as asg


@pytest.fixture
def make_study(app):
    """make_study(queries=3, results=4, ...) -> study id; everything is removed afterwards."""
    made = []

    def make(queries=3, results=4, serps=False, ai=False, progress=None, types='organic', **settings):
        with app.app_context():
            study = Study(name='Assignment', status=1, created_at=datetime.now(), live_link_mode=False,
                          visible=True, assessable_result_types_text=types, result_count=None,
                          group_by_query=True, limit_by_query=False, limit_per_participant=False,
                          assess_failed=False, global_duplicate_filtering=False)
            for k, v in settings.items():
                setattr(study, k, v)
            db.session.add(study)
            db.session.flush()
            qt = db.session.query(QuestionType).filter_by(display='true_false').first()
            for pos in (1, 2):
                db.session.add(Question(title=f'Q{pos}', position=pos, study_id=study.id, questiontype_id=qt.id))
            for qi in range(queries):
                q = Query(query=f'query {qi}', study_id=study.id, created_at=datetime.now())
                db.session.add(q)
                db.session.flush()
                for pos in range(1, results + 1):
                    url = f'site{qi}-{pos}.org/page'
                    r = Result(study_id=study.id, query_id=q.id, position=pos, url='https://' + url, normalized_url=url)
                    db.session.add(r)
                    db.session.flush()
                    state = progress(qi, pos) if progress else 1
                    if state is not None:
                        db.session.add(ResultSource(result_id=r.id, progress=state, created_at=datetime.now()))
                if serps:
                    db.session.add(Serp(study_id=study.id, query_id=q.id, page=1, file_path='x.zip', progress=1))
                if ai:
                    db.session.add(ResultAi(study_id=study.id, query_id=q.id))
            db.session.commit()
            made.append(study.id)
            return study.id

    yield make
    with app.app_context():
        for sid in made:
            for model in (Answer, ResultSource):
                if model is ResultSource:
                    ids = [r.id for r in db.session.query(Result).filter_by(study_id=sid)]
                    db.session.query(ResultSource).filter(ResultSource.result_id.in_(ids or [-1])).delete(synchronize_session=False)
                else:
                    db.session.query(Answer).filter_by(study_id=sid).delete()
            for model in (Result, Serp, ResultAi, Question, Query):
                db.session.query(model).filter_by(study_id=sid).delete()
            p_ids = [p.id for p in db.session.query(Participant).filter(Participant.name.like(f'asg{sid}-%'))]
            for pid in p_ids:
                p = db.session.get(Participant, pid)
                p.studies.clear()
                db.session.delete(p)
            db.session.delete(db.session.get(Study, sid))
        db.session.commit()


def new_participant(sid, n):
    p = Participant(name=f'asg{sid}-{n}', password=1000 + n, created_at=datetime.now())
    p.studies.append(db.session.get(Study, sid))
    db.session.add(p)
    db.session.commit()
    return p


def work(sid, p, finish=True, max_rounds=200):
    """Lets a participant assess everything they get (like clicking through). Returns the items they got."""
    study = db.session.get(Study, sid)
    for _ in range(max_rounds):
        good, bad = asg.check_open_answers(study, p)
        assert bad == [], 'an assigned item was dropped by the check'
        if not good:
            if not asg.assign_next(study, p):
                break
            continue
        if not finish:
            break
        t, item_id = asg.item_type_of(good[0])
        fk = getattr(Answer, t.fk)
        for a in db.session.query(Answer).filter(Answer.participant_id == p.id, fk == item_id):
            a.status, a.value = 1, 'true'
        db.session.commit()
    return asg.participant_progress(study, p)


def queries_of(progress):
    return {v['query'] for v in progress.values()}


# --- one rule for assignment and check ------------------------------------------------------------

def test_unscraped_and_url_less_items_are_never_assigned(app, make_study):
    # assess_failed: failed (-1) and captured (1) pages count, not yet scraped (0) or missing sources do not
    sid = make_study(queries=1, results=5, progress=lambda q, pos: {1: 1, 2: -1, 3: 0, 4: None, 5: 1}[pos],
                     assess_failed=True, group_by_query=False)
    with app.app_context():
        r5 = db.session.query(Result).filter_by(study_id=sid, position=5).first()
        r5.normalized_url = ''
        db.session.commit()
        p = new_participant(sid, 1)
        got = work(sid, p)
        positions = sorted(db.session.get(Result, k[1]).position for k in got)
        assert positions == [1, 2]                       # and no assigned item was dropped (checked in work)


def test_settings_changed_mid_study_drop_open_items_once(app, make_study):
    sid = make_study(queries=1, results=4, group_by_query=False)
    with app.app_context():
        study = db.session.get(Study, sid)
        p = new_participant(sid, 1)
        work(sid, p, finish=False)                      # one item assigned, still open
        (kind, item_id), = asg.participant_progress(study, p).keys()
        db.session.query(ResultSource).filter_by(result_id=item_id).update({'progress': 0})   # page no longer captured
        db.session.commit()
        good, bad = asg.check_open_answers(study, p)
        assert good == [] and len(bad) == 2              # both questions of that item
        for a in bad:                                    # as the assessment page does
            db.session.delete(a)
        db.session.commit()
        got = work(sid, p)                               # the item does not come back
        assert item_id not in {k[1] for k in got} and len(got) == 3


# --- limits ---------------------------------------------------------------------------------------

def test_item_limit_without_query_limit_set(app, make_study):
    """Before: max_queries_per_participant empty (None) -> crash 'None > 0' as soon as items ran out."""
    sid = make_study(queries=3, results=4, group_by_query=False, limit_per_participant=True,
                     max_results_per_participant=5, max_queries_per_participant=None)
    with app.app_context():
        p = new_participant(sid, 1)
        got = work(sid, p)
        assert len(got) == 5 and all(v['done'] for v in got.values())


def test_query_limit(app, make_study):
    sid = make_study(queries=4, results=3, limit_by_query=True, max_queries_per_participant=2)
    with app.app_context():
        got = work(sid, new_participant(sid, 1))
        assert len(queries_of(got)) == 2 and len(got) == 6


def test_item_limit_with_queries_takes_part_of_a_query(app, make_study):
    sid = make_study(queries=2, results=5, serps=True, types='organic,serp',
                     limit_per_participant=True, max_results_per_participant=4)
    with app.app_context():
        got = work(sid, new_participant(sid, 1))
        assert len(got) == 4 and len(queries_of(got)) == 1
        kinds = [k[0] for k in got]
        assert kinds.count('serp') == 1                    # both types are represented


# --- even distribution ----------------------------------------------------------------------------

def test_queries_are_spread_evenly_over_participants(app, make_study):
    sid = make_study(queries=5, results=2, limit_by_query=True, max_queries_per_participant=2)
    with app.app_context():
        per_query = {}
        for n in range(10):                                # 10 participants x 2 queries = 4 per query
            for q in queries_of(work(sid, new_participant(sid, n))):
                per_query[q] = per_query.get(q, 0) + 1
        assert sorted(per_query.values()) == [4, 4, 4, 4, 4]


def test_items_of_different_types_are_counted_separately(app, make_study):
    """Before: counts were keyed by the bare id, so Result 7 and Serp 7 were counted together."""
    sid = make_study(queries=3, results=1, serps=True, types='organic,serp', group_by_query=False,
                     limit_per_participant=True, max_results_per_participant=1)
    with app.app_context():
        per_item = {}
        for n in range(12):                                # 6 items, 12 participants with 1 item each
            for key in work(sid, new_participant(sid, n)):
                per_item[key] = per_item.get(key, 0) + 1
        assert len(per_item) == 6 and set(per_item.values()) == {2}


def test_drop_outs_do_not_block_a_query(app, make_study):
    sid = make_study(queries=2, results=2, limit_by_query=True, max_queries_per_participant=1)
    with app.app_context():
        a = new_participant(sid, 1)
        first = queries_of(work(sid, a, finish=False))     # gets a query and leaves
        # B gets the other query (A's is taken while A may still be working)
        b_query = queries_of(work(sid, new_participant(sid, 2)))
        assert b_query != first
        # 4 hours later A's open assignment no longer counts: C gets A's query, not a third participant on B's
        db.session.query(Answer).filter_by(participant_id=a.id).update({'created_at': datetime.now() - timedelta(hours=4)})
        db.session.commit()
        c_query = queries_of(work(sid, new_participant(sid, 3)))
        assert c_query == first
        # A can still finish the items later
        assert all(v['done'] for v in work(sid, a).values())


# --- duplicates -----------------------------------------------------------------------------------

def test_duplicate_url_takes_over_the_earlier_answer(app, make_study):
    sid = make_study(queries=2, results=2, global_duplicate_filtering=True)
    with app.app_context():
        q0, q1 = db.session.query(Query).filter_by(study_id=sid).order_by(Query.id).all()
        dup = db.session.query(Result).filter_by(query_id=q1.id, position=1).first()
        dup.normalized_url = db.session.query(Result).filter_by(query_id=q0.id, position=1).first().normalized_url
        db.session.commit()
        p = new_participant(sid, 1)
        got = work(sid, p)
        assert len(got) == 4
        copied = db.session.query(Answer).filter_by(participant_id=p.id, result_id=dup.id).all()
        assert {a.status for a in copied} == {1} and {a.value for a in copied} == {'true'}


# --- the participant pages ------------------------------------------------------------------------

def test_participant_pages_with_item_limit_mode(app, client, make_study):
    sid = make_study(queries=2, results=3, group_by_query=False, limit_per_participant=True,
                     max_results_per_participant=2, max_queries_per_participant=None, live_link_mode=True)
    r = client.post(f'/join/{sid}', data={'new': 'y'})
    pid = int(r.location.rstrip('/').rsplit('/', 1)[1])
    with app.app_context():
        db.session.get(Participant, pid).name = f'asg{sid}-route'
        db.session.commit()
    for _ in range(2):
        page = client.get(f'/assessment/{pid}/{sid}', follow_redirects=True)
        assert page.status_code == 200
        with app.app_context():
            open_answers = db.session.query(Answer).filter_by(participant_id=pid, status=0).all()
            q_ids = [a.question_id for a in open_answers]
        assert len(q_ids) == 2
        r = client.post(f'/assessment/{pid}/{sid}', data={f'question_{q}': 'true' for q in q_ids} | {'submit': '1'})
        assert r.status_code == 302
    done = client.get(f'/assessment/{pid}/{sid}', follow_redirects=True)
    assert done.status_code == 200
    with app.app_context():
        assert db.session.query(Answer).filter_by(participant_id=pid, status=1).count() == 4     # 2 items x 2 questions
    overview = client.get(f'/study/{sid}/assessments/{pid}')
    assert overview.status_code == 200
