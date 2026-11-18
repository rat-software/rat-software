"""
E-mail to the researchers of a study when its data collection or its classification is finished
(run every few minutes by export_worker.py).

Each event is mailed once: study.collection_notified_at / classification_notified_at remember it.
While work is going on again (new queries scraped, new results uploaded, classifiers added), the
date is cleared, so the next completion is mailed as well.
"""
from datetime import datetime

from flask import current_app
from flask_mail import Message

from .. import db, mail
from ..models import Study
from .collection import classification_progress, collection_progress, study_counts


def _send(study, subject, body):
    recipients = [u.email for u in study.users if getattr(u, 'email', None)]
    if not recipients or not current_app.config.get('MAIL_SERVER') and not current_app.config.get('MAIL_SIMULATE'):
        return False
    base = (current_app.config.get('RAT_BASE_URL') or '').rstrip('/')
    link = f"\n\nOpen the study: {base}/study/{study.id}" if base else ''
    try:
        mail.send(Message(subject=subject, sender=current_app.config.get('SECURITY_EMAIL_SENDER'),
                          recipients=recipients, body=f"Hello,\n\n{body}{link}\n\nRAT"))
        return True
    except Exception:
        current_app.logger.exception('Could not send the notification mail for study %s', study.id)
        return False


def check_studies(now=None):
    """Mails finished collections / classifications. Returns the number of mails sent."""
    now = now or datetime.utcnow()
    sent = 0
    studies = Study.query.filter(Study.status != 4, Study.deletion_started_at.is_(None)).all()
    for study in studies:
        try:
            sent += _check(study, now)
        except Exception:
            db.session.rollback()
            current_app.logger.exception('Notification check failed for study %s', study.id)
    return sent


def _check(study, now):
    sent = 0
    if not study.live_link_mode:
        c = collection_progress(study.id)
        if c['total'] and c['percent'] < 100:
            study.collection_notified_at = None                 # still collecting: mail when done
        elif c['total'] and study.collection_notified_at is None:
            failed = f" {c['failed']} page(s) could not be saved (you can recapture them on the study page)." if c['failed'] else ''
            if _send(study, f'RAT: data collection of "{study.name}" is finished',
                     f'the data collection of your study "{study.name}" is finished: {c["pages_finished"]} result page(s) '
                     f'processed.{failed}'):
                sent += 1
            study.collection_notified_at = now
    p = classification_progress(study)
    if p and p['expected']:
        if p['percent'] < 100:
            study.classification_notified_at = None
        elif study.classification_notified_at is None:
            names = ', '.join(c.display_name or c.name for c in study.classifier)
            if _send(study, f'RAT: classification of "{study.name}" is finished',
                     f'the automatic classification of your study "{study.name}" ({names}) is finished. '
                     f'The results are on the analysis page and in the export.'):
                sent += 1
            study.classification_notified_at = now
    db.session.commit()
    return sent
