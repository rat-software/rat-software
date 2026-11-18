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
            from app.models import Option, RangeStudy, StudyURLFilter
            q_ids = [q.id for q in db.session.query(Question).filter_by(study_id=sid)]
            db.session.query(Option).filter(Option.question_id.in_(q_ids or [-1])).delete(synchronize_session=False)
            db.session.query(RangeStudy).filter_by(study=sid).delete()
            for model in (Result, Serp, ResultAi, Question, Query, StudyURLFilter):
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


# --- one set of numbers for researchers and participants ------------------------------------------

def test_summary_is_capped_by_limit_and_by_what_exists(app, make_study):
    sid = make_study(queries=2, results=3, group_by_query=False, limit_per_participant=True,
                     max_results_per_participant=10)
    with app.app_context():
        study = db.session.get(Study, sid)
        p = new_participant(sid, 1)
        work(sid, p, finish=False)
        totals = asg.assessable_totals(study)
        assert totals == (6, 2)
        n = asg.summary(study, asg.participant_progress(study, p), totals)
        assert n == {'unit': 'items', 'all': 6, 'open': 6, 'closed': 0, 'skipped': 0}   # limit 10, but only 6 exist
        work(sid, p)
        n = asg.summary(study, asg.participant_progress(study, p), totals)
        assert n == {'unit': 'items', 'all': 6, 'open': 0, 'closed': 6, 'skipped': 0}
        # the researcher's list uses the same rows
        assert asg.summary(study, asg.progress_rows(study)[p.id], totals) == n


def test_summary_counts_queries_in_query_mode(app, make_study):
    sid = make_study(queries=3, results=2, limit_by_query=True, max_queries_per_participant=2)
    with app.app_context():
        study = db.session.get(Study, sid)
        p = new_participant(sid, 1)
        work(sid, p)
        n = asg.summary(study, asg.participant_progress(study, p), asg.assessable_totals(study))
        assert n == {'unit': 'queries', 'all': 2, 'open': 0, 'closed': 2, 'skipped': 0}


def test_query_evaluation_stats_count_all_types(app, make_study):
    from app.views.analysis_func import get_query_evaluation_stats
    sid = make_study(queries=1, results=2, serps=True, types='organic,serp', group_by_query=False)
    with app.app_context():
        p1, p2 = new_participant(sid, 1), new_participant(sid, 2)
        work(sid, p1)                                   # p1 assesses all 3 items
        work(sid, p2, finish=False)                     # p2 has one open
        (row,) = get_query_evaluation_stats(db.session.get(Study, sid))
        assert row['items'] == 3 and row['progress_pct'] == 100.0
        assert row['participants_count'] == 1 and row['open_answers'] == 1


def test_collection_progress_same_on_both_pages(app, make_study):
    from app.models import Scraper
    from app.utils.collection import collection_progress
    from app.views.analysis_func import get_result_stats
    from app.views.study import check_and_update_status
    sid = make_study(queries=1, results=4, progress=lambda q, pos: {1: 1, 2: -1, 3: 0, 4: 1}[pos])
    with app.app_context():
        q = db.session.query(Query).filter_by(study_id=sid).first()
        db.session.add_all([Scraper(study_id=sid, query_id=q.id, progress=1, counter=1),
                            Scraper(study_id=sid, query_id=q.id, progress=-1, counter=3)])
        db.session.query(ResultSource).filter(ResultSource.progress == -1,
                                              ResultSource.result_id.in_(db.session.query(Result.id).filter_by(study_id=sid))) \
            .update({'counter': 3}, synchronize_session=False)
        db.session.commit()
        c = collection_progress(sid)
        # 2 scraper jobs (both finished) + 4 pages (3 finished: 1, -1 after 3 attempts, 1; one still open)
        assert (c['total'], c['finished'], c['percent']) == (6, 5, 83)
        study = db.session.get(Study, sid)
        _, percent = check_and_update_status(study)
        assert percent == 83 and get_result_stats(study)['Collection Status'] == '83%'
        db.session.query(Scraper).filter_by(study_id=sid).delete()
        db.session.commit()
