"""
Complete deletion of a study (app/utils/study_deletion.py, POST /study/<id>/delete).

A study with results, answers, classifier output, participants and sources
is deleted; a second study that shares one participant and one source must
stay untouched.
"""
from datetime import datetime

import pytest
from sqlalchemy import text

from app import db


def _count(sql, **p):
    return db.session.execute(text(sql), p).scalar()


@pytest.fixture
def two_studies(app):
    """Study A (to delete) and study B (kept), sharing participant 'shared' and one source."""
    from app.models import (Study, User, Query, Serp, Result, Source, ResultSource, Participant,
                            Question, QuestionType, Answer, Classifier, ClassifierResult, ClassifierIndicator)
    with app.app_context():
        user = User.query.filter_by(email='admin@example.com').first()
        qt = QuestionType.query.first()
        clf = Classifier(name='seo', display_name='SEO')
        db.session.add(clf)
        ids = {}
        shared_participant = Participant(name='shared', password=1, created_at=datetime.now())
        shared_source = Source(url='https://shared.example', file_path='shared.zip')
        db.session.add_all([shared_participant, shared_source])
        for key in ('A', 'B'):
            s = Study(name=f'Study {key}', status=0, created_at=datetime.now(), visible=True,
                      live_link_mode=False, limit_per_participant=False, skippable=False,
                      show_description_after_join=False, global_duplicate_filtering=False)
            s.users.append(user)
            db.session.add(s)
            db.session.flush()
            q = Query(query=f'q{key}', study_id=s.id)
            db.session.add(q); db.session.flush()
            serp = Serp(study_id=s.id, query_id=q.id, page=1, file_path=f'serp_{key}.zip')
            db.session.add(serp); db.session.flush()
            r = Result(url=f'https://{key}.example', study_id=s.id, query_id=q.id, serp_id=serp.id)
            db.session.add(r); db.session.flush()
            own_source = Source(url=f'https://{key}.example', file_path=f'source_{key}.zip')
            db.session.add(own_source); db.session.flush()
            db.session.add_all([ResultSource(result_id=r.id, source_id=own_source.id),
                                ResultSource(result_id=r.id, source_id=shared_source.id)])
            only_here = Participant(name=f'only_{key}', password=1, created_at=datetime.now())
            db.session.add(only_here); db.session.flush()
            s.participants.append(only_here)
            s.participants.append(shared_participant)
            question = Question(title='Q', position=1, study=s, questiontype=qt)
            db.session.add(question); db.session.flush()
            for p in (only_here, shared_participant):
                db.session.add(Answer(study_id=s.id, participant_id=p.id, question_id=question.id,
                                      result_id=r.id, value='1', status=1))
            db.session.add(ClassifierResult(classifier_id=clf.id, result_id=r.id, study_id=s.id, value='x'))
            db.session.add(ClassifierIndicator(classifier_id=clf.id, result_id=r.id, study_id=s.id,
                                               indicator='i', value='v'))
            ids[key] = {'study': s.id, 'participant': only_here.id, 'source': own_source.id}
        db.session.commit()
        ids['shared_participant'] = shared_participant.id
        ids['shared_source'] = shared_source.id
    yield ids
    from app.utils.study_deletion import delete_study_rows
    with app.app_context():
        db.session.remove()
        with db.engine.begin() as conn:
            for key in ('A', 'B'):
                delete_study_rows(conn, ids[key]['study'])
            conn.execute(text('DELETE FROM participant WHERE id = :p'), {'p': ids['shared_participant']})
            conn.execute(text('DELETE FROM source WHERE id = :s'), {'s': ids['shared_source']})
            conn.execute(text("DELETE FROM classifier WHERE name = 'seo'"))


def _delete(app, study_id):
    from app.utils.study_deletion import delete_study_rows
    with app.app_context():
        with db.engine.begin() as conn:
            return delete_study_rows(conn, study_id)


class TestDeleteStudyRows:

    def test_study_and_all_its_rows_are_gone(self, app, two_studies):
        sid = two_studies['A']['study']
        _delete(app, sid)
        with app.app_context():
            for table in ('result', 'answer', 'classifier_result', 'classifier_indicator', 'serp', 'query', 'question'):
                assert _count(f'SELECT count(*) FROM {table} WHERE study = :s', s=sid) == 0, table
            assert _count('SELECT count(*) FROM study WHERE id = :s', s=sid) == 0
            assert _count('SELECT count(*) FROM participant_study WHERE study = :s', s=sid) == 0

    def test_other_study_is_untouched(self, app, two_studies):
        other = two_studies['B']['study']
        _delete(app, two_studies['A']['study'])
        with app.app_context():
            assert _count('SELECT count(*) FROM result WHERE study = :s', s=other) == 1
            assert _count('SELECT count(*) FROM answer WHERE study = :s', s=other) == 2
            assert _count('SELECT count(*) FROM classifier_indicator WHERE study = :s', s=other) == 1

    def test_participants(self, app, two_studies):
        _delete(app, two_studies['A']['study'])
        with app.app_context():
            exists = lambda pid: _count('SELECT count(*) FROM participant WHERE id = :p', p=pid) == 1  # noqa: E731
            assert not exists(two_studies['A']['participant']), 'participant only in A must be deleted'
            assert exists(two_studies['shared_participant']), 'shared participant must stay'
            assert exists(two_studies['B']['participant'])

    def test_sources_and_files(self, app, two_studies):
        stats, files = _delete(app, two_studies['A']['study'])
        with app.app_context():
            exists = lambda sid: _count('SELECT count(*) FROM source WHERE id = :s', s=sid) == 1  # noqa: E731
            assert not exists(two_studies['A']['source']), 'source only used by A must be deleted'
            assert exists(two_studies['shared_source']), 'source also used by B must stay'
        assert set(files) == {'serp_A.zip', 'source_A.zip'}
        assert stats['participants'] == 1 and stats['sources'] == 1


class TestSurveyAnswersOfSharedParticipants:

    def test_only_answers_of_deleted_study_are_removed(self, app, two_studies):
        import json
        a, b = two_studies['A']['study'], two_studies['B']['study']
        pid = two_studies['shared_participant']
        with app.app_context():
            db.session.execute(text('UPDATE participant SET pre_survey_answers = :pre, post_survey_answers = :post WHERE id = :p'),
                               {'pre': json.dumps({str(a): {'age': '30'}, str(b): {'age': '31'}}),
                                'post': json.dumps({str(a): {'q': 'x'}}), 'p': pid})
            db.session.commit()
        stats, _ = _delete(app, a)
        with app.app_context():
            pre, post = db.session.execute(
                text('SELECT pre_survey_answers, post_survey_answers FROM participant WHERE id = :p'), {'p': pid}).one()
        assert json.loads(pre) == {str(b): {'age': '31'}}
        assert post is None
        assert stats['survey_answers_removed'] == 1


class TestDeleteRoute:

    def test_post_deletes_study_directly_and_reports_it(self, app, auth_client, two_studies, monkeypatch):
        from app.utils import study_deletion
        monkeypatch.setattr(study_deletion, 'delete_files', lambda *a, **k: 0)
        sid = two_studies['A']['study']
        r = auth_client.post(f'/study/{sid}/delete', data={'submit': 'Confirm'}, follow_redirects=True)
        assert r.status_code == 200
        assert b'Study A' in r.data and b'has been deleted completely' in r.data
        with app.app_context():
            assert _count('SELECT count(*) FROM study WHERE id = :s', s=sid) == 0
            assert _count('SELECT count(*) FROM study WHERE id = :s', s=two_studies['B']['study']) == 1

    def test_failed_deletion_keeps_study_and_shows_error(self, app, auth_client, two_studies, monkeypatch):
        from app.utils import study_deletion

        def boom(conn, study_id):
            raise RuntimeError('simulated database error')

        monkeypatch.setattr(study_deletion, 'delete_study_rows', boom)
        sid = two_studies['A']['study']
        r = auth_client.post(f'/study/{sid}/delete', data={'submit': 'Confirm'}, follow_redirects=True)
        assert b'could not be deleted' in r.data
        with app.app_context():
            assert _count('SELECT count(*) FROM study WHERE id = :s', s=sid) == 1


class TestDeleteFiles:

    def test_local_folder_fallback_stays_inside_folder(self, tmp_path):
        from app.utils.study_deletion import delete_files
        (tmp_path / 'a.zip').write_text('x')
        outside = tmp_path.parent / 'outside.zip'
        outside.write_text('x')
        try:
            removed = delete_files(['a.zip', '../outside.zip', 'missing.zip'], local_folder=str(tmp_path))
            assert removed == 1
            assert not (tmp_path / 'a.zip').exists()
            assert outside.exists()
        finally:
            outside.unlink(missing_ok=True)


# ─────────────────────────────────────────────────────────────────────────────
# Very large studies: background deletion with progress
# ─────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def sync_background(monkeypatch):
    """Run the background thread synchronously and skip file deletion."""
    from app.utils import study_deletion

    class _SyncThread:
        def __init__(self, target, args, **kwargs):
            self.target, self.args = target, args

        def start(self):
            self.target(*self.args)

    monkeypatch.setattr(study_deletion.threading, 'Thread', _SyncThread)
    monkeypatch.setattr(study_deletion, 'delete_files', lambda *a, **k: 0)
    return study_deletion


class TestBackgroundDeletion:

    def test_chunked_deletion_removes_study_and_keeps_other(self, app, two_studies, sync_background, monkeypatch):
        monkeypatch.setattr(sync_background, 'CHUNK_SIZE', 1)   # many small steps
        sid = two_studies['A']['study']
        sync_background.run_background_deletion(app, db, sid)
        with app.app_context():
            assert _count('SELECT count(*) FROM study WHERE id = :s', s=sid) == 0
            assert _count('SELECT count(*) FROM answer WHERE study = :s', s=sid) == 0
            assert _count('SELECT count(*) FROM study WHERE id = :s', s=two_studies['B']['study']) == 1
            assert _count('SELECT count(*) FROM answer WHERE study = :s', s=two_studies['B']['study']) == 2

    def test_large_study_goes_to_background_from_the_delete_button(self, app, auth_client, two_studies,
                                                                   sync_background, monkeypatch):
        monkeypatch.setattr(sync_background, 'BACKGROUND_THRESHOLD', 0)
        sid = two_studies['A']['study']
        r = auth_client.post(f'/study/{sid}/delete', data={'submit': 'Confirm'}, follow_redirects=True)
        assert b'deleted in the background' in r.data
        with app.app_context():
            assert _count('SELECT count(*) FROM study WHERE id = :s', s=sid) == 0

    def test_status_endpoint(self, app, auth_client, two_studies):
        sid = two_studies['A']['study']
        with app.app_context():
            db.session.execute(text('UPDATE study SET deletion_started_at = :t, deletion_heartbeat_at = :t, '
                                    'deletion_total = 100 WHERE id = :s'), {'t': datetime.utcnow(), 's': sid})
            db.session.commit()
        body = auth_client.get(f'/study/{sid}/deletion_status').get_json()
        assert body['state'] == 'running'   # fresh heartbeat: another worker may be deleting it
        assert 0 <= body['percent'] <= 99
        assert auth_client.get('/study/999999/deletion_status').get_json()['state'] == 'done'

    def test_interrupted_deletion_can_be_resumed(self, app, auth_client, two_studies, sync_background):
        sid = two_studies['A']['study']
        with app.app_context():
            db.session.execute(text("UPDATE study SET deletion_started_at = :t, deletion_heartbeat_at = :t, "
                                    "deletion_total = 10 WHERE id = :s"),
                               {'t': datetime(2026, 1, 1), 's': sid})
            db.session.commit()
        page = auth_client.get('/dashboard').data
        assert b'Deletion was interrupted' in page and b'Resume' in page
        r = auth_client.post(f'/study/{sid}/delete', data={'submit': 'Confirm'}, follow_redirects=True)
        assert b'has been resumed' in r.data
        with app.app_context():
            assert _count('SELECT count(*) FROM study WHERE id = :s', s=sid) == 0


class TestStudyIsLockedWhileDeleting:

    def _mark(self, app, sid):
        with app.app_context():
            db.session.execute(text('UPDATE study SET deletion_started_at = :t, deletion_heartbeat_at = :t '
                                    'WHERE id = :s'), {'t': datetime.utcnow(), 's': sid})
            db.session.commit()

    def test_researcher_pages_redirect_to_dashboard(self, app, auth_client, two_studies):
        sid = two_studies['A']['study']
        self._mark(app, sid)
        r = auth_client.get(f'/study/{sid}', follow_redirects=False)
        assert r.status_code == 302 and 'dashboard' in r.location

    def test_participants_cannot_join(self, app, client, two_studies):
        sid = two_studies['A']['study']
        self._mark(app, sid)
        assert client.get(f'/join/{sid}').status_code == 404
        assert client.get(f'/join/{two_studies["B"]["study"]}').status_code == 200

    def test_dashboard_shows_progress_bar(self, app, auth_client, two_studies):
        self._mark(app, two_studies['A']['study'])
        page = auth_client.get('/dashboard').data
        assert b'rat-deletion' in page and b'deletion_status' in page
