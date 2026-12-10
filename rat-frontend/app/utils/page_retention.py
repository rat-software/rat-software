"""
Retention of the saved result pages (the screenshots and HTML of the result web pages in the storage).

With STORAGE_RETENTION_MONTHS > 0 the saved pages of a study are removed that many months after its last
activity: the last saved page or the last answer of a participant. Before that, the researchers of the study
get an e-mail 30 days and 7 days before; the study page shows the date all the time. They can extend the
period once (super admins always) and should export the study with its saved pages to keep them.

What is removed: the page files in the storage. Everything else stays: results, answers, classifications,
SERP screenshots and images. The removed pages are marked with source.capture_status 'expired' (their
file_path is kept, so nothing tries to save them again); participants are no longer shown such results.

A page used by several studies is removed only when the retention of all of them has passed. Pages no study
uses any more (left over from studies deleted by old RAT versions) are removed once they are older than the
retention period.

Screenshots of pages only classifiers use (no study shows them to participants) are removed
STORAGE_STRIP_SCREENSHOTS_DAYS days after they were saved; the HTML stays (classifiers use it). Until then a
study can still decide that participants assess these results. Such pages get capture_status 'partial' and
the note STRIPPED_NOTE in source.error_code; the study page warns when participants are to assess them.

export_worker.py runs run_retention() every hour; `flask page-retention` shows what is due.
"""
import calendar
import logging
from datetime import datetime, timedelta

import requests
from flask import current_app
from flask_mail import Message
from sqlalchemy import bindparam, text

from .. import db, mail
from ..models import Study
from .net import server_side_url

log = logging.getLogger(__name__)

WARN_DAYS = 30        # first notice: this many days before the removal
REMIND_DAYS = 7       # reminder
EXPIRED = 'expired'   # source.capture_status of a removed page

# every link between a saved page (source) and a study
_LINKS = """SELECT rs.source AS src, r.study AS study FROM result_source rs JOIN result r ON r.id = rs.result
            WHERE rs.source IS NOT NULL
            UNION SELECT source, study FROM result_ai_source WHERE source IS NOT NULL
            UNION SELECT source, study FROM result_image WHERE source IS NOT NULL"""
_KEPT = "src.file_path IS NOT NULL AND src.file_path <> '' AND COALESCE(src.capture_status, '') <> 'expired'"


def retention_months():
    return int(current_app.config.get('STORAGE_RETENTION_MONTHS') or 0)


def add_months(when, months):
    """The same day `months` later (the last day of the month if that day does not exist)."""
    month = when.month - 1 + months
    year, month = when.year + month // 12, month % 12 + 1
    return when.replace(year=year, month=month, day=min(when.day, calendar.monthrange(year, month)[1]))


def _as_datetime(value):
    if value is None or isinstance(value, datetime):
        return value
    return datetime.fromisoformat(str(value)[:26])          # SQLite returns text


def last_activity(study_id=None):
    """{study id: (last activity, number of kept pages)} of the studies that still have saved pages."""
    only = 'AND l.study = :sid' if study_id else ''
    p = {'sid': study_id} if study_id else {}
    pages = db.session.execute(text(f"""
        SELECT l.study, max(src.created_at), count(DISTINCT src.id) FROM ({_LINKS}) l
        JOIN source src ON src.id = l.src WHERE {_KEPT} {only} GROUP BY l.study"""), p).all()
    if not pages:
        return {}
    answers = dict(db.session.execute(text(
        "SELECT study, max(created_at) FROM answer WHERE study IS NOT NULL "
        + ('AND study = :sid ' if study_id else '') + "GROUP BY study"), p).all())
    out = {}
    for sid, last_page, n in pages:
        dates = [d for d in (_as_datetime(last_page), _as_datetime(answers.get(sid))) if d]
        out[sid] = (max(dates) if dates else datetime(2000, 1, 1), n)
    return out


def deadline(study, last, months=None):
    """When the saved pages of the study are removed."""
    months = months or retention_months()
    candidates = [add_months(last, months)]
    if study.pages_keep_until:
        candidates.append(study.pages_keep_until)
    if study.pages_warned_at:                                # never earlier than 30 days after the notice
        candidates.append(study.pages_warned_at + timedelta(days=WARN_DAYS))
    return max(candidates)


def study_state(study, is_admin=False, now=None):
    """What the study page shows: None (retention off), or a dict with the date / the removal."""
    months = retention_months()
    if not months:
        return None
    now = now or datetime.utcnow()
    info = last_activity(study.id).get(study.id)
    if info is None:
        return {'months': months, 'deleted_at': study.pages_deleted_at} if study.pages_deleted_at else None
    last, pages = info
    when = deadline(study, last, months)
    return {'months': months, 'pages': pages, 'deadline': when, 'last_activity': last,
            'deleted_at': study.pages_deleted_at, 'soon': when - now <= timedelta(days=WARN_DAYS),
            'can_extend': bool(is_admin) or not (study.pages_extended or 0)}


def extend(study, now=None):
    """Keep the saved pages `months` longer from today (or from the current date, whichever is later)."""
    now = now or datetime.utcnow()
    months = retention_months()
    info = last_activity(study.id).get(study.id)
    current = deadline(study, info[0], months) if info else now
    study.pages_keep_until = add_months(max(current, now), months)
    study.pages_extended = (study.pages_extended or 0) + 1
    study.pages_warned_at = study.pages_reminded_at = None   # a new notice before the new date
    db.session.commit()
    return study.pages_keep_until


# ---- the hourly run -------------------------------------------------------------------------------------------

def _mail(study, subject, body):
    """True when the researchers were told (or mail is switched off: then the study page is the notice)."""
    recipients = [u.email for u in study.users if getattr(u, 'email', None)]
    cfg = current_app.config
    if not recipients or not (cfg.get('MAIL_SERVER') or cfg.get('MAIL_SIMULATE')):
        return True
    base = (cfg.get('RAT_BASE_URL') or '').rstrip('/')
    link = f"\n\nOpen the study: {base}/study/{study.id}" if base else ''
    try:
        mail.send(Message(subject=subject, sender=cfg.get('SECURITY_EMAIL_SENDER'), recipients=recipients,
                          body=f"Hello,\n\n{body}{link}\n\nRAT"))
        return True
    except Exception:
        log.exception('Could not send the retention notice for study %s', study.id)
        return False


def _notice(study, when, pages, months, reminder):
    day = when.strftime('%d %B %Y')
    first = 'Reminder: in one week, ' if reminder else ''
    return (f'RAT: saved pages of "{study.name}" will be removed on {day}',
            f'{first}the {pages} saved result page(s) of your study "{study.name}" will be removed on {day}: '
            f'saved pages are kept for {months} months after the last activity of a study (last saved page or '
            f'answer).\n\nTo keep them, export the study with its saved pages (Export page, "with the saved '
            f'pages") before that day. You can also extend the period on the study page.\n\nOnly the saved pages '
            f'are removed; results, answers and classifications stay in RAT.')


def _remove_files(names):
    """Remove files through the storage service (or a local STORAGE_FOLDER). False if that failed."""
    cfg = current_app.config
    base, key = cfg.get('STORAGE_BASE_URL', ''), cfg.get('API_UPLOAD_KEY', '')
    if base and key:
        try:
            for i in range(0, len(names), 500):
                r = requests.post(server_side_url(base).rstrip('/') + '/delete', json={'filenames': names[i:i + 500]},
                                  headers={'X-API-Key': key}, timeout=120)
                r.raise_for_status()
            return True
        except Exception:
            log.exception('The storage service could not remove the saved pages')
            return False
    from .study_deletion import delete_files
    folder = cfg.get('STORAGE_FOLDER', '')
    if not folder:
        return False
    delete_files(names, local_folder=folder)
    return True


def _expire(source_ids, now):
    """Remove the files of these pages and mark them. Returns the number of removed pages."""
    done = 0
    ids = list(source_ids)
    for i in range(0, len(ids), 1000):
        chunk = ids[i:i + 1000]
        rows = db.session.execute(text(f"SELECT src.id, src.file_path FROM source src WHERE src.id IN :ids AND {_KEPT}")
                                  .bindparams(bindparam('ids', expanding=True)), {'ids': chunk}).all()
        if not rows:
            continue
        if not _remove_files([r[1] for r in rows]):
            db.session.rollback()
            break                                         # try again in the next run
        db.session.execute(text("UPDATE source SET capture_status = :s WHERE id IN :ids")
                           .bindparams(bindparam('ids', expanding=True)), {'s': EXPIRED, 'ids': [r[0] for r in rows]})
        db.session.commit()
        done += len(rows)
    return done


def _expired_studies(activity):
    """Studies whose retention has passed (their pages were removed, and nothing new came since)."""
    return {s.id for s in Study.query.filter(Study.pages_deleted_at.isnot(None)).all()
            if s.id not in activity or s.pages_deleted_at >= activity[s.id][0]}


def _remove_study_pages(study, activity, now):
    links = db.session.execute(text(f"""
        SELECT l.src, l.study FROM ({_LINKS}) l WHERE l.src IN (
            SELECT l2.src FROM ({_LINKS}) l2 JOIN source src ON src.id = l2.src WHERE l2.study = :sid AND {_KEPT})"""),
        {'sid': study.id}).all()
    done = _expired_studies(activity) | {study.id}
    blocked = {src for src, sid in links if sid not in done}      # still needed by another study
    removed = _expire({src for src, _ in links} - blocked, now)
    study.pages_deleted_at = now
    study.pages_warned_at = study.pages_reminded_at = study.pages_keep_until = None
    db.session.commit()
    log.info('Retention: removed %s saved page(s) of study %s (%s kept for other studies)', removed, study.id, len(blocked))
    return removed


# ---- screenshots of pages only classifiers use ----------------------------------------------------------------

STRIPPED_NOTE = 'Screenshot removed: only classifiers use the page'
STRIP_BATCH = 2000          # pages per hourly run (the storage rewrites each one)


def strip_days():
    """Days after which the screenshot of a page only classifiers use is removed; None: never."""
    value = current_app.config.get('STORAGE_STRIP_SCREENSHOTS_DAYS')
    return None if value in (None, '') or int(value) < 0 else int(value)


def assessing_studies():
    """({studies whose participants assess web results}, {... AI sources}) with saved pages, see
    collection.needed_page_types."""
    from .collection import needed_page_types
    organic, ai = set(), set()
    for study in Study.query.filter(Study.live_link_mode.isnot(True)).all():
        need = needed_page_types(study, for_assessment_only=True)
        if 'organic' in need:
            organic.add(study.id)
        if 'ai_source' in need:
            ai.add(study.id)
    return organic, ai


def strippable(now=None, limit=STRIP_BATCH):
    """Pages saved with a screenshot more than strip_days() ago that no study shows to participants."""
    days = strip_days()
    if days is None:
        return []
    now = now or datetime.utcnow()
    organic, ai = assessing_studies()
    stmt = text(f"""
        SELECT src.id, src.file_path FROM source src
        WHERE {_KEPT} AND src.capture_status = 'complete' AND src.created_at < :before
          AND (EXISTS (SELECT 1 FROM result_source rs WHERE rs.source = src.id)
               OR EXISTS (SELECT 1 FROM result_ai_source a WHERE a.source = src.id))
          AND NOT EXISTS (SELECT 1 FROM result_source rs JOIN result r ON r.id = rs.result
                          WHERE rs.source = src.id AND r.study IN :organic)
          AND NOT EXISTS (SELECT 1 FROM result_ai_source a WHERE a.source = src.id AND a.study IN :ai)
          AND NOT EXISTS (SELECT 1 FROM result_image i WHERE i.source = src.id)
        ORDER BY src.id LIMIT :limit""").bindparams(bindparam('organic', expanding=True),
                                                     bindparam('ai', expanding=True))
    return db.session.execute(stmt, {'before': now - timedelta(days=days), 'organic': list(organic) or [-1],
                                     'ai': list(ai) or [-1], 'limit': limit}).all()


def _strip_files(names):
    """Remove the screenshots from these saved pages (storage service, POST /compact). False if that failed."""
    cfg = current_app.config
    base, key = cfg.get('STORAGE_BASE_URL', ''), cfg.get('API_UPLOAD_KEY', '')
    if not (base and key):
        return False
    try:
        r = requests.post(server_side_url(base).rstrip('/') + '/compact', headers={'X-API-Key': key}, timeout=600,
                          json={'filenames': names, 'strip_screenshot': True})
        r.raise_for_status()
        return not r.json().get('failed')
    except Exception:
        log.exception('The storage service could not remove the screenshots')
        return False


def strip_classifier_screenshots(now=None):
    """Remove the screenshots of pages only classifiers use (HTML stays). Returns the number of pages."""
    days = strip_days()
    rows = strippable(now)
    done = 0
    for i in range(0, len(rows), 200):
        chunk = rows[i:i + 200]
        if not _strip_files([r[1] for r in chunk]):
            break                                          # again in the next run
        db.session.execute(text("UPDATE source SET capture_status = 'partial', "
                                "error_code = COALESCE(error_code, '') || :note WHERE id IN :ids")
                           .bindparams(bindparam('ids', expanding=True)),
                           {'note': f'{STRIPPED_NOTE} (after {days} days); ', 'ids': [r[0] for r in chunk]})
        db.session.commit()
        done += len(chunk)
    if done:
        log.info('Removed the screenshots of %s page(s) only classifiers use', done)
    return done


def stripped_for_assessment(study):
    """Pages of result types participants assess whose screenshot was removed (only classifiers used them when
    it was removed): {'organic': n, 'ai_source': m}."""
    from .collection import needed_page_types
    need = needed_page_types(study, for_assessment_only=True)
    out, note = {}, f'%{STRIPPED_NOTE}%'
    if 'organic' in need:
        out['organic'] = db.session.execute(text("""
            SELECT count(DISTINCT src.id) FROM source src JOIN result_source rs ON rs.source = src.id
            JOIN result r ON r.id = rs.result WHERE r.study = :sid AND src.capture_status = 'partial'
            AND src.error_code LIKE :note"""), {'sid': study.id, 'note': note}).scalar() or 0
    if 'ai_source' in need:
        out['ai_source'] = db.session.execute(text("""
            SELECT count(DISTINCT src.id) FROM source src JOIN result_ai_source a ON a.source = src.id
            WHERE a.study = :sid AND src.capture_status = 'partial' AND src.error_code LIKE :note"""),
            {'sid': study.id, 'note': note}).scalar() or 0
    return {k: v for k, v in out.items() if v}


def screenshot_state(study):
    """What the study page says about removed screenshots: None, or {'days', 'stripped', 'classifier_only'}."""
    days = strip_days()
    stripped = stripped_for_assessment(study)
    if days is None and not stripped:
        return None
    from .collection import needed_page_types
    return {'days': days, 'stripped': sum(stripped.values()),
            'classifier_only': bool(needed_page_types(study) - needed_page_types(study, for_assessment_only=True))}


def due(now=None):
    """[(study, last activity, pages, deadline, what happens next)] of all studies with saved pages."""
    now = now or datetime.utcnow()
    months = retention_months()
    out = []
    activity = last_activity()
    for study in Study.query.filter(Study.id.in_(list(activity))).all() if activity else []:
        last, pages = activity[study.id]
        when = deadline(study, last, months)
        if study.deletion_started_at:
            step = 'study is being deleted'
        elif not study.pages_warned_at:
            step = 'notice' if now >= when - timedelta(days=WARN_DAYS) else 'nothing yet'
        elif not study.pages_reminded_at:
            step = 'reminder' if now >= when - timedelta(days=REMIND_DAYS) else 'notified'
        else:
            step = 'removal' if now >= when else 'reminded'
        out.append((study, last, pages, when, step))
    return sorted(out, key=lambda r: r[3])


def run_retention(now=None):
    """One pass: notices, reminders, removals. Returns a dict with the counts."""
    now = now or datetime.utcnow()
    months = retention_months()
    counts = {'notices': 0, 'reminders': 0, 'studies_removed': 0, 'pages_removed': 0, 'unused_removed': 0,
              'screenshots_removed': 0}
    try:
        counts['screenshots_removed'] = strip_classifier_screenshots(now)
    except Exception:
        db.session.rollback()
        log.exception('Removing the screenshots of pages only classifiers use failed')
    if not months:
        return counts
    activity = last_activity()
    for study, last, pages, when, step in due(now):
        try:
            if study.pages_warned_at and when - now > timedelta(days=WARN_DAYS + 1):
                study.pages_warned_at = study.pages_reminded_at = None     # extended, or new activity
                db.session.commit()
                continue
            if step == 'notice':
                when = max(when, now + timedelta(days=WARN_DAYS))
                if _mail(study, *_notice(study, when, pages, months, reminder=False)):
                    study.pages_warned_at = now
                    counts['notices'] += 1
            elif step == 'reminder':
                if _mail(study, *_notice(study, when, pages, months, reminder=True)):
                    study.pages_reminded_at = now
                    counts['reminders'] += 1
            elif step == 'removal':
                counts['pages_removed'] += _remove_study_pages(study, activity, now)
                counts['studies_removed'] += 1
            db.session.commit()
        except Exception:
            db.session.rollback()
            log.exception('Retention failed for study %s', study.id)
    # pages no study uses any more, older than the retention period
    unused = [r[0] for r in db.session.execute(text(f"""
        SELECT src.id FROM source src WHERE {_KEPT} AND src.created_at < :before
          AND NOT EXISTS (SELECT 1 FROM result_source rs WHERE rs.source = src.id)
          AND NOT EXISTS (SELECT 1 FROM result_ai_source a WHERE a.source = src.id)
          AND NOT EXISTS (SELECT 1 FROM result_image i WHERE i.source = src.id)"""),
        {'before': add_months(now, -months)}).all()]
    if unused:
        counts['unused_removed'] = _expire(unused, now)
    return counts
