"""
Background worker for report exports.

The export page queues an ``export_job``; this process builds the ZIP (Excel + CSV) in
EXPORT_FOLDER, mails the researcher a link and deletes exports after EXPORT_RETENTION_DAYS.
Every NOTIFY_SECONDS it also mails researchers whose data collection or classification has finished
(app/utils/study_notifications.py).
Every hour it handles the retention of the saved result pages and removes the screenshots of pages only
classifiers use (app/utils/page_retention.py).
Run it next to the web app on the frontend server (see README, "Background exports"):

    python export_worker.py           # runs until stopped (systemd: rat-export-worker.service)
    python export_worker.py --once    # process all waiting exports and clean up, then exit
"""
import argparse
import os
import shutil
import sys
import time
import traceback
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from flask_mail import Message  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app import app, db, mail  # noqa: E402
from app.models import ExportJob, Study  # noqa: E402

POLL_SECONDS = 10
NOTIFY_SECONDS = 300
RETENTION_SECONDS = 3600                  # saved pages past their retention (app/utils/page_retention.py)
HEARTBEAT_STALE = timedelta(minutes=15)   # a running job without a sign of life for this long was interrupted
ORPHAN_MIN_AGE = timedelta(hours=1)       # files in EXPORT_FOLDER without a job (e.g. study deleted)

log = app.logger


def export_folder():
    folder = app.config['EXPORT_FOLDER']
    os.makedirs(folder, exist_ok=True)
    return folder


def claim_next_job():
    """Take the oldest waiting job; SKIP LOCKED keeps two workers from taking the same one."""
    q = ExportJob.query.filter(ExportJob.status == 'queued').order_by(ExportJob.id)
    if db.engine.dialect.name == 'postgresql':
        q = q.with_for_update(skip_locked=True)
    job = q.first()
    if job is None:
        db.session.rollback()
        return None
    now = datetime.utcnow()
    job.status, job.started_at, job.heartbeat_at, job.progress = 'running', now, now, 'Starting'
    db.session.commit()
    return job


def _progress(job):
    def update(text_):
        job.progress = text_[:200]
        job.heartbeat_at = datetime.utcnow()
        db.session.commit()
    return update


def run_job(job):
    """Build the export of one job and record the result."""
    from app.views.export import build_export_zip
    import json

    folder = export_folder()
    study = db.session.get(Study, job.study_id)
    final_name = f"rat_export_study{job.study_id}_job{job.id}_{datetime.now().strftime('%Y-%m-%d_%H%M')}.zip"
    final_path = os.path.join(folder, final_name)
    part_path = final_path + '.part'
    try:
        if study is None:
            raise RuntimeError('The study no longer exists.')
        free_mb = shutil.disk_usage(folder).free / 1024 / 1024
        if free_mb < app.config['EXPORT_MIN_FREE_MB']:
            raise RuntimeError(f'Not enough disk space on the server for the export ({free_mb:.0f} MB free). '
                               'Please contact the administrators.')
        started = time.perf_counter()
        sheets = json.loads(job.sheets) if job.sheets else []
        build_export_zip(study, set(sheets), part_path, progress=_progress(job), include_archive=job.include_archive)
        os.replace(part_path, final_path)
        job.status, job.progress, job.error = 'done', None, None
        job.file_name, job.file_size = final_name, os.path.getsize(final_path)
        job.finished_at = datetime.utcnow()
        job.expires_at = job.finished_at + timedelta(days=app.config['EXPORT_RETENTION_DAYS'])
        db.session.commit()
        log.info("Export job %s (study %s) done in %.1f s, %d bytes", job.id, job.study_id,
                 time.perf_counter() - started, job.file_size)
    except Exception as e:
        db.session.rollback()
        log.error("Export job %s (study %s) failed: %s\n%s", job.id, job.study_id, e, traceback.format_exc())
        for path in (part_path, final_path):
            if os.path.exists(path):
                os.remove(path)
        job = db.session.get(ExportJob, job.id)
        job.status, job.progress = 'failed', None
        job.error = str(e)[:2000] or e.__class__.__name__
        job.finished_at = datetime.utcnow()
        job.expires_at = job.finished_at + timedelta(days=app.config['EXPORT_RETENTION_DAYS'])
        db.session.commit()
    send_mail(job)


def send_mail(job):
    """Tell the researcher that the export is ready (or failed). Mail problems never fail the job."""
    user = job.user
    if not user or not user.email or not (app.config.get('MAIL_SERVER') or app.config.get('MAIL_SIMULATE')):
        return
    study_name = job.study.name if job.study else f'#{job.study_id}'
    base = app.config.get('RAT_BASE_URL', '').rstrip('/')
    page = f"{base}/{job.study_id}/export" if base else None
    where = f"Download it here: {page}" if page else "Download it on the export page of the study in RAT."
    if job.status == 'done':
        subject = f"RAT: your export of \"{study_name}\" is ready"
        body = (f"Hello,\n\nthe export of the study \"{study_name}\" is ready ({job.file_size / 1024 / 1024:.1f} MB).\n"
                f"{where}\n\nIt will be available until {job.expires_at:%Y-%m-%d} (UTC) and then deleted.\n\nRAT")
    else:
        subject = f"RAT: the export of \"{study_name}\" failed"
        body = (f"Hello,\n\nthe export of the study \"{study_name}\" could not be created:\n{job.error}\n\n"
                f"You can start it again on the export page{': ' + page if page else ''}.\n\nRAT")
    try:
        mail.send(Message(subject=subject, sender=app.config.get('SECURITY_EMAIL_SENDER'),
                          recipients=[user.email], body=body))
    except Exception:
        log.exception("Could not send the export mail for job %s", job.id)


def recover_interrupted_jobs():
    """Running jobs without a heartbeat were interrupted (server restart, worker killed)."""
    limit = datetime.utcnow() - HEARTBEAT_STALE
    for job in ExportJob.query.filter(ExportJob.status == 'running', ExportJob.heartbeat_at < limit).all():
        job.status, job.progress = 'failed', None
        job.error = 'The export was interrupted (server restart). Please start it again.'
        job.finished_at = datetime.utcnow()
        job.expires_at = job.finished_at + timedelta(days=app.config['EXPORT_RETENTION_DAYS'])
        log.warning("Export job %s was interrupted", job.id)
    db.session.commit()


def clean_up():
    """Delete expired exports and files that belong to no export (e.g. of a deleted study)."""
    folder = export_folder()
    now = datetime.utcnow()
    for job in ExportJob.query.filter(ExportJob.expires_at < now).all():
        if job.file_name:
            path = os.path.join(folder, job.file_name)
            try:
                if os.path.isfile(path):
                    os.remove(path)
            except OSError:
                log.warning("Could not delete expired export %s; trying again later", job.file_name)
                continue
        db.session.delete(job)
    db.session.commit()
    if ExportJob.query.filter(ExportJob.status == 'running').first() is not None:
        return      # another worker is writing its files right now
    known = {name for (name,) in db.session.query(ExportJob.file_name).filter(ExportJob.file_name.isnot(None))}
    for entry in os.scandir(folder):
        try:
            age = now - datetime.utcfromtimestamp(entry.stat().st_mtime)
            if entry.name in known or age < ORPHAN_MIN_AGE:
                continue
            if entry.is_file():
                os.remove(entry.path)
            elif entry.is_dir():
                shutil.rmtree(entry.path, ignore_errors=True)   # temp folder of an interrupted export
        except OSError:
            log.warning("Could not delete %s from the export folder; trying again later", entry.name)


def work(once=False):
    last_cleanup = last_notify = last_retention = None
    while True:
        with app.app_context():
            try:
                if last_cleanup is None or time.monotonic() - last_cleanup > 600:
                    recover_interrupted_jobs()
                    clean_up()
                    last_cleanup = time.monotonic()
                if last_notify is None or time.monotonic() - last_notify > NOTIFY_SECONDS:
                    from app.utils.study_notifications import check_studies
                    last_notify = time.monotonic()
                    sent = check_studies()
                    if sent:
                        log.info("Sent %d notification mail(s) about finished studies", sent)
                if last_retention is None or time.monotonic() - last_retention > RETENTION_SECONDS:
                    from app.utils.page_retention import run_retention
                    last_retention = time.monotonic()
                    counts = run_retention()
                    if any(counts.values()):
                        log.info("Retention of saved pages: %s", counts)
                job = claim_next_job()
                if job is not None:
                    run_job(job)
                    continue
            except Exception:
                db.session.rollback()
                log.exception("Export worker error")
            finally:
                db.session.remove()
        if once:
            return
        time.sleep(POLL_SECONDS)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    parser.add_argument('--once', action='store_true', help='process waiting exports, clean up, then exit')
    work(once=parser.parse_args().once)
