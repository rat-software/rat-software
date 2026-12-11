"""
Block B: copy of a study design, methods record and codebook in the export, e-mail when the data
collection or the classification of a study is finished.
"""
import io
import json
import zipfile
from datetime import datetime

import pytest

from app import db
from app.models import (Option, Participant, Query, Question, RangeStudy, Result, ResultSource, Study,
                        StudyURLFilter, User)

from .test_assignment import make_study, new_participant, work  # noqa: F401  (fixture and helpers)


def _own(app, sid):
    with app.app_context():
        s = db.session.get(Study, sid)
        s.users.append(User.query.filter_by(email='admin@example.com').first())
        db.session.commit()


def _remove(app, sid):
    with app.app_context():
        for model in (Option,):
            q_ids = [q.id for q in db.session.query(Question).filter_by(study_id=sid)]
            db.session.query(model).filter(model.question_id.in_(q_ids or [-1])).delete(synchronize_session=False)
        for model in (Question, Query, StudyURLFilter):
            db.session.query(model).filter_by(study_id=sid).delete()
        db.session.query(RangeStudy).filter_by(study=sid).delete()
        s = db.session.get(Study, sid)
        s.users, s.classifier, s.searchengines, s.assessment_result_types = [], [], [], []
        db.session.delete(s)
        db.session.commit()


# --- copy of a study design ---------------------------------------------------------------------------

def test_copy_takes_the_design_but_no_data(app, auth_client, make_study):
    sid = make_study(queries=2, results=2, pre_survey_json='[{"id": "age"}]', completion_text='Thanks!',
                     ratings_per_item=3, panel_completion_url='https://app.prolific.com/submissions/complete?cc=X',
                     llm_classifiers_json='[{"id": "a", "display_name": "Stance"}]')
    _own(app, sid)
    with app.app_context():
        q = db.session.query(Question).filter_by(study_id=sid, position=1).first()
        db.session.add(Option(question_id=q.id, value='1', label='Yes', position=1))
        db.session.add(RangeStudy(study=sid, range_start=1, range_end=5))
        db.session.add(StudyURLFilter(study_id=sid, url='wikipedia', exclude=True, include=False))
        db.session.commit()
        work(sid, new_participant(sid, 1))
    r = auth_client.post(f'/study/{sid}/copy', data={'name': 'Follow-up study'})
    new_id = int(r.location.rstrip('/').rsplit('/', 1)[1])
    try:
        with app.app_context():
            new = db.session.get(Study, new_id)
            assert new.name == 'Follow-up study' and new.status == 0
            assert (new.pre_survey_json, new.completion_text, new.ratings_per_item) == ('[{"id": "age"}]', 'Thanks!', 3)
            assert json.loads(new.llm_classifiers_json)[0]['display_name'] == 'Stance'
            assert new.panel_completion_url is None                      # belongs to one panel study
            assert [q.title for q in sorted(new.questions, key=lambda q: q.position)] == ['Q1', 'Q2']
            assert [o.label for o in sorted(new.questions, key=lambda q: q.position)[0].options] == ['Yes']
            assert [(r.range_start, r.range_end) for r in db.session.query(RangeStudy).filter_by(study=new_id)] == [(1, 5)]
            assert [f.url for f in new.study_url_filters] == ['wikipedia']
            assert new.queries == [] and new.participants == [] and new.answers == []
            assert db.session.query(Result).filter_by(study_id=new_id).count() == 0
            assert [u.email for u in new.users] == ['admin@example.com']
    finally:
        _remove(app, new_id)
    r = auth_client.post(f'/study/{sid}/copy', data={'name': 'With queries', 'with_queries': '1'})
    new_id = int(r.location.rstrip('/').rsplit('/', 1)[1])
    try:
        with app.app_context():
            assert sorted(q.query for q in db.session.get(Study, new_id).queries) == ['query 0', 'query 1']
    finally:
        _remove(app, new_id)


def test_only_researchers_of_the_study_can_copy(app, client, make_study):
    sid = make_study(queries=1, results=1)
    assert client.post(f'/study/{sid}/copy').status_code in (302, 401, 403)
    with app.app_context():
        assert db.session.query(Study).filter(Study.name.like('Copy of%')).count() == 0


# --- methods record and codebook ------------------------------------------------------------------------

def test_export_contains_methods_record_and_codebook(app, make_study, tmp_path):
    from app.views.export import build_export_zip
    tasks = [{'id': 'a', 'display_name': 'Stance', 'model': 'llama3', 'base_url': 'https://api.example.org/v1',
              'api_key': 'gAAAAAsecret', 'prompt': 'Query "{query}". Answer: {"stance": "PRO"}', 'system_prompt': 'You are careful.'}]
    sid = make_study(queries=2, results=2, group_by_query=False, ratings_per_item=2, llm_classifiers_json=json.dumps(tasks))
    with app.app_context():
        for n in range(2):
            work(sid, new_participant(sid, n))
        study = db.session.get(Study, sid)
        path = tmp_path / 'export.zip'
        build_export_zip(study, ['assessments', 'participants', 'agreement'], str(path))
    with zipfile.ZipFile(path) as z:
        methods = z.read('methods.md').decode('utf-8')
        codebook = z.read('codebook.csv').decode('utf-8-sig')
    assert '# Methods record: Assignment' in methods
    assert 'Search queries: 2' in methods and '8 organic results' not in methods and '4 organic results' in methods
    assert 'each result was given to 2 participants' in methods
    assert 'Joined: 2; gave at least one assessment: 2' in methods
    assert 'LLM task: Stance' in methods and 'llama3 via api.example.org' in methods and 'You are careful.' in methods
    assert 'gAAAA' not in methods                                          # no API keys
    assert 'page text cut to 3000 characters' in methods                   # a task without input_format: text
    assert 'Assessments,Status Code,"0 = assigned, not answered; 1 = answered; 2 = skipped."' in codebook
    assert 'Participants,Quality Hints,' in codebook


# --- e-mail when finished -------------------------------------------------------------------------------

@pytest.fixture
def sent_mails(app, monkeypatch):
    from app.utils import study_notifications as sn
    mails = []
    monkeypatch.setattr(sn, '_send', lambda study, subject, body: mails.append((study.id, subject, body)) or True)
    return mails


def test_mail_once_when_collection_is_finished(app, make_study, sent_mails):
    from app.utils.study_notifications import check_studies
    # page 3 still being retried, the others captured or failed for good
    sid = make_study(queries=1, results=3, progress=lambda q, pos: {1: 1, 2: -1, 3: 0}[pos])
    with app.app_context():
        db.session.query(ResultSource).filter(ResultSource.progress == -1).update({'counter': 3}, synchronize_session=False)
        db.session.commit()
        check_studies()
        assert [m for m in sent_mails if m[0] == sid] == []                # not finished yet
        db.session.query(ResultSource).filter(ResultSource.result_id.in_(
            db.session.query(Result.id).filter_by(study_id=sid)), ResultSource.progress == 0).update({'progress': 1}, synchronize_session=False)
        db.session.commit()
        check_studies()
        mine = [m for m in sent_mails if m[0] == sid]
        assert len(mine) == 1 and 'data collection of "Assignment" is finished' in mine[0][1]
        assert '1 page(s) could not be saved' in mine[0][2]
        check_studies()
        assert len([m for m in sent_mails if m[0] == sid]) == 1             # only once
        # new pages to collect: the next completion is mailed again
        r = db.session.query(Result).filter_by(study_id=sid).first()
        db.session.add(ResultSource(result_id=r.id, progress=0, created_at=datetime.now()))
        db.session.commit()
        check_studies()
        assert db.session.get(Study, sid).collection_notified_at is None


def test_archived_and_live_studies_get_no_mail(app, make_study, sent_mails):
    from app.utils.study_notifications import check_studies
    a = make_study(queries=1, results=1)
    b = make_study(queries=1, results=1, live_link_mode=True)
    with app.app_context():
        db.session.get(Study, a).status = 4
        db.session.commit()
        check_studies()
    assert not [m for m in sent_mails if m[0] in (a, b)]


def test_existing_studies_are_marked_as_notified_by_the_migration():
    import os
    src = open(os.path.join(os.path.dirname(__file__), '..', '..', 'rat-frontend', 'migrations', 'versions',
                            '0012_study_notifications.py'), encoding='utf-8').read()
    assert "UPDATE study SET collection_notified_at = now()" in src
    assert "down_revision = '0011_participant_quality_panels'" in src


def test_worker_runs_the_check():
    import os
    src = open(os.path.join(os.path.dirname(__file__), '..', '..', 'rat-frontend', 'export_worker.py'), encoding='utf-8').read()
    assert 'check_studies()' in src and 'NOTIFY_SECONDS = 300' in src


def test_methods_record_names_the_html_input(app, make_study):
    # LLM task with input_format "html" (universal_llm: cleaned HTML of the page instead of its text)
    from app.utils.methods_record import methods_markdown
    tasks = [{'id': 'a', 'display_name': 'Links', 'model': 'm', 'base_url': 'https://api.example.org/v1',
              'prompt': 'Count the links.', 'input_format': 'html', 'max_context': 15000}]
    sid = make_study(queries=1, results=1, llm_classifiers_json=json.dumps(tasks))
    with app.app_context():
        text = methods_markdown(db.session.get(Study, sid))
    assert 'page HTML (links, images, structure; without scripts, styles and head) cut to 15000 characters' in text
    assert 'the page HTML follows after "HTML:"' in text
