"""
Background report exports: queueing on the export page, export_worker.py, download access,
the one-time notice, deleting and cleaning up (rat-frontend/app/views/export.py, export_worker.py).
"""
import io
import os
import re
import zipfile
from datetime import datetime, timedelta

import pytest
import xlsxwriter

from app import app as flask_app, db
from .test_routes_access import _ensure_user, _login


@pytest.fixture
def export_dir(tmp_path):
    old = flask_app.config.get('EXPORT_FOLDER')
    flask_app.config['EXPORT_FOLDER'] = str(tmp_path)
    flask_app.extensions['mail'].suppress = True
    yield tmp_path
    flask_app.config['EXPORT_FOLDER'] = old


@pytest.fixture
def jobs_cleanup(app):
    yield
    from app.models import ExportJob
    with app.app_context():
        ExportJob.query.delete()
        db.session.commit()


def _jobs(app, study_id):
    from app.models import ExportJob
    with app.app_context():
        return [(j.id, j.status, j.sheets) for j in ExportJob.query.filter_by(study_id=study_id).all()]


def _run_worker(app):
    import export_worker
    with flask_app.extensions['mail'].record_messages() as outbox:
        export_worker.work(once=True)
    return outbox


def _sheet_names(data):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return re.findall(r'<sheet name="([^"]+)"', z.read('xl/workbook.xml').decode())


class TestQueueing:
    def test_post_queues_one_job_and_returns_to_the_page(self, app, auth_client, study_id, export_dir, jobs_cleanup):
        r = auth_client.post(f'/{study_id}/export', data={'sheets': ['study_metadata', 'result_stats']})
        assert r.status_code == 302 and r.location.endswith(f'/{study_id}/export')
        auth_client.post(f'/{study_id}/export', data={'sheets': ['study_metadata']})   # double click
        jobs = _jobs(app, study_id)
        assert len(jobs) == 1 and jobs[0][1] == 'queued'
        assert jobs[0][2] == '["study_metadata", "result_stats"]'

    def test_waiting_job_is_listed(self, auth_client, study_id, export_dir, jobs_cleanup):
        auth_client.post(f'/{study_id}/export', data={'sheets': ['study_metadata']})
        assert b'Waiting' in auth_client.get(f'/{study_id}/export').data


class TestWorker:
    def test_builds_zip_mails_and_notifies_once(self, app, auth_client, study_id, export_dir, jobs_cleanup):
        app.config['MAIL_SERVER'] = 'localhost'
        auth_client.post(f'/{study_id}/export', data={'sheets': ['study_metadata', 'result_stats']})
        outbox = _run_worker(app)
        (job_id, status, _), = _jobs(app, study_id)
        assert status == 'done'
        assert len(outbox) == 1 and 'is ready' in outbox[0].subject and outbox[0].recipients == ['admin@example.com']

        page = auth_client.get('/dashboard', follow_redirects=True).data
        assert b'is ready' in page
        assert b'is ready' not in auth_client.get('/dashboard', follow_redirects=True).data   # only once

        r = auth_client.get(f'/export/{job_id}/download')
        assert r.status_code == 200
        with zipfile.ZipFile(io.BytesIO(r.data)) as z:
            names = z.namelist()
            xlsx = next(n for n in names if n.endswith('.xlsx'))
            assert 'README.txt' in names
            assert _sheet_names(z.read(xlsx)) == ['Study Overview', 'Result Stats']
        r.close()

    def test_failed_job_is_reported(self, app, auth_client, study_id, export_dir, jobs_cleanup, monkeypatch):
        import app.views.export as export_module

        def broken(*args, **kwargs):
            raise RuntimeError('database went away')
        monkeypatch.setattr(export_module, 'build_export_zip', broken)
        auth_client.post(f'/{study_id}/export', data={'sheets': ['study_metadata']})
        _run_worker(app)
        (_, status, _), = _jobs(app, study_id)
        assert status == 'failed'
        assert b'database went away' in auth_client.get(f'/{study_id}/export').data
        assert os.listdir(export_dir) == []

    def test_interrupted_and_expired_jobs(self, app, study_id, export_dir, jobs_cleanup):
        import export_worker
        from app.models import ExportJob
        with app.app_context():
            stale = ExportJob(study_id=study_id, status='running', sheets='[]', created_at=datetime.utcnow(),
                              heartbeat_at=datetime.utcnow() - timedelta(hours=1))
            old = ExportJob(study_id=study_id, status='done', sheets='[]', created_at=datetime.utcnow(),
                            file_name='old.zip', expires_at=datetime.utcnow() - timedelta(minutes=1))
            db.session.add_all([stale, old]); db.session.commit()
            (export_dir / 'old.zip').write_bytes(b'x')
            export_worker.recover_interrupted_jobs()
            assert db.session.get(ExportJob, stale.id).status == 'failed'
            export_worker.clean_up()
            assert db.session.get(ExportJob, old.id) is None
            assert not (export_dir / 'old.zip').exists()


class TestAccess:
    def _done_job(self, app, study_id, export_dir):
        from app.models import ExportJob
        (export_dir / 'r.zip').write_bytes(b'PK')
        with app.app_context():
            job = ExportJob(study_id=study_id, status='done', sheets='[]', file_name='r.zip', file_size=2,
                            created_at=datetime.utcnow(), finished_at=datetime.utcnow(),
                            expires_at=datetime.utcnow() + timedelta(days=7), notified=True)
            db.session.add(job); db.session.commit()
            return job.id

    def test_other_researchers_cannot_download_or_delete(self, app, study_id, export_dir, jobs_cleanup):
        job_id = self._done_job(app, study_id, export_dir)
        with app.app_context():
            _ensure_user('other@example.com')
        other = _login(app, 'other@example.com')
        assert other.get(f'/export/{job_id}/download').status_code == 404
        assert other.post(f'/export/{job_id}/delete').status_code == 404
        assert (export_dir / 'r.zip').exists()

    def test_member_can_delete(self, app, auth_client, study_id, export_dir, jobs_cleanup):
        job_id = self._done_job(app, study_id, export_dir)
        assert auth_client.post(f'/export/{job_id}/delete').status_code == 302
        assert not (export_dir / 'r.zip').exists()
        assert _jobs(app, study_id) == []

    def test_not_logged_in(self, client, study_id):
        assert client.get('/export/1/download').status_code == 302


def test_long_tables_continue_on_further_sheets():
    import pandas as pd
    from app.views.export import write_sheet, sheet_names
    assert sheet_names('Classifier Indicators', 5, max_rows=2) == [
        'Classifier Indicators', 'Classifier Indicators (2)', 'Classifier Indicators (3)']
    assert all(len(n) <= 31 for n in sheet_names('A' * 31, 10, max_rows=3))
    out = io.BytesIO()
    wb = xlsxwriter.Workbook(out, {'in_memory': True})
    names = write_sheet(wb, 'Data', pd.DataFrame({'n': range(5)}), wb.add_format(), max_rows=2)
    wb.close()
    assert names == ['Data', 'Data (2)', 'Data (3)']
    with zipfile.ZipFile(io.BytesIO(out.getvalue())) as z:
        rows = [len(re.findall(r'<row ', z.read(f'xl/worksheets/sheet{i}.xml').decode())) for i in (1, 2, 3)]
    assert rows == [3, 3, 2]     # header + 2, header + 2, header + 1
