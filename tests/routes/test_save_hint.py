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
