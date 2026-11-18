"""
System status for super admins (/admin/status): which servers reported recently (central log in the
database), how much work is waiting (scraper, pages, classifiers, exports, deletions), free disk space
and whether e-mail is set up. Read only, a few grouped queries.
"""
import os
import shutil
from datetime import datetime, timedelta

from flask import current_app
from sqlalchemy import func

from .. import db
from ..models import ClassifierResult, ExportJob, LogEntry, ResultAiSource, ResultImage, ResultSource, Scraper, Study

QUIET_MINUTES = 30        # a server without a log line for longer is shown as quiet


def servers(now=None):
    """[{'server', 'source', 'last', 'minutes', 'warnings', 'errors', 'quiet'}] from the last 7 days."""
    now = now or datetime.utcnow()
    try:
        rows = db.session.query(LogEntry.server, LogEntry.source, func.max(LogEntry.logged_at)).filter(
            LogEntry.logged_at >= now - timedelta(days=7)).group_by(LogEntry.server, LogEntry.source).all()
        problems = dict(((s, src, lvl), n) for s, src, lvl, n in db.session.query(
            LogEntry.server, LogEntry.source, LogEntry.level, func.count(LogEntry.id)).filter(
            LogEntry.logged_at >= now - timedelta(hours=24), LogEntry.level.in_(['WARNING', 'ERROR', 'CRITICAL'])
        ).group_by(LogEntry.server, LogEntry.source, LogEntry.level).all())
    except Exception:
        db.session.rollback()
        return None                                  # table log_entry missing (migration 0010)
    out = []
    for server, source, last in sorted(rows, key=lambda r: (r[1] or '', r[0] or '')):
        minutes = int((now - last).total_seconds() // 60)
        out.append({'server': server or '?', 'source': source, 'last': last, 'minutes': minutes,
                    'warnings': problems.get((server, source, 'WARNING'), 0),
                    'errors': problems.get((server, source, 'ERROR'), 0) + problems.get((server, source, 'CRITICAL'), 0),
                    'quiet': minutes > QUIET_MINUTES})
    return out


def queues():
    def count(query):
        try:
            return query.scalar() or 0
        except Exception:
            db.session.rollback()
            return None
    open_or_retry = lambda progress, counter: ((progress == 0) | ((progress == -1) & (counter < 3)))
    return [
        ('Search result pages to scrape', count(db.session.query(func.count(Scraper.id)).filter(open_or_retry(Scraper.progress, Scraper.counter)))),
        ('Result pages to save', count(db.session.query(func.count(ResultSource.id)).filter(open_or_retry(ResultSource.progress, ResultSource.counter)))),
        ('AI source pages to save', count(db.session.query(func.count(ResultAiSource.id)).filter(open_or_retry(ResultAiSource.progress, ResultAiSource.counter)))),
        ('Images to save', count(db.session.query(func.count(ResultImage.id)).filter(open_or_retry(ResultImage.progress, ResultImage.counter)))),
        ('Classifier runs in process', count(db.session.query(func.count(ClassifierResult.id)).filter(ClassifierResult.value == 'in process'))),
        ('Exports waiting or running', count(db.session.query(func.count(ExportJob.id)).filter(ExportJob.status.in_(['queued', 'running'])))),
        ('Studies being deleted', count(db.session.query(func.count(Study.id)).filter(Study.deletion_started_at.isnot(None)))),
    ]


def disks():
    cfg = current_app.config
    places = [('Export folder', cfg.get('EXPORT_FOLDER')), ('Storage folder', cfg.get('STORAGE_FOLDER') or os.environ.get('STORAGE_FOLDER')),
              ('Frontend log folder', os.path.join(os.path.dirname(current_app.root_path), 'logs'))]
    out = []
    for label, path in places:
        if not path or not os.path.isdir(path):
            continue
        usage = shutil.disk_usage(path)
        out.append({'label': label, 'path': path, 'free_gb': round(usage.free / 1024 ** 3, 1),
                    'used_pct': round(100 * (usage.total - usage.free) / usage.total), 'low': usage.free < 5 * 1024 ** 3})
    return out


def mail_state():
    cfg = current_app.config
    if cfg.get('MAIL_SIMULATE'):
        return 'simulated (local tests): e-mails are written to the log, not sent'
    if cfg.get('MAIL_SERVER') and cfg.get('MAIL_PASSWORD'):
        return f"set up ({cfg.get('MAIL_SERVER')})"
    return 'not set up: no export and notification e-mails'
