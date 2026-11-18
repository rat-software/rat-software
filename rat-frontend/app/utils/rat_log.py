"""
Log file of the frontend, in the format of the central backend log (rat-backend/rat_logging.py):

    rat-frontend/logs/rat-frontend_YYYY-MM-DD.log
    2026-11-18 14:32:05 | INFO     | mail          | rat-web | pid 4711 | E-mail sent to ...

RAT_LOG_DIR (environment) puts it into another directory, e.g. the backend's log directory when
frontend and backend run on the same server. app.logger and the loggers below 'app' (e.g.
app.utils.study_deletion) write into it as well, and so does the export worker.

Central log in the database: the same lines also go into the table log_entry of the RAT database
(rat_logging.DatabaseLogHandler, source "rat-frontend"), next to the lines of all backend servers;
the log page (/admin/logs) reads them from there. RAT_DB_LOG=false switches this off.

E-mails: every sent e-mail is logged (recipient, subject). With MAIL_SIMULATE=true nothing is sent;
the complete e-mail (with its links) is written to the log instead - for local tests without a mail server.
"""
import logging
import os
import re
import sys

FRONTEND_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
BACKEND_DIR = os.path.join(os.path.dirname(FRONTEND_DIR), 'rat-backend')
DEFAULT_LOG_DIR = os.path.join(FRONTEND_DIR, 'logs')


def setup(app):
    """File log for the frontend; returns the 'rat' root logger, or None without rat-backend/rat_logging.py."""
    if BACKEND_DIR not in sys.path:
        sys.path.append(BACKEND_DIR)
    try:
        import rat_logging
    except ImportError:
        app.logger.warning('rat-backend/rat_logging.py not found: the frontend writes no log file')
        return None
    root = rat_logging.setup_logging(prefix='rat-frontend', log_dir=DEFAULT_LOG_DIR,
                                     db_dsn=app.config.get('SQLALCHEMY_DATABASE_URI') or '')
    file_handlers = [h for h in root.handlers
                     if isinstance(h, (rat_logging.DailyFileHandler, rat_logging.DatabaseLogHandler))]
    for handler in file_handlers:
        if handler not in app.logger.handlers:
            app.logger.addHandler(handler)
    if app.logger.level == logging.NOTSET or app.logger.level > logging.INFO:
        app.logger.setLevel(logging.INFO)
    _connect_mail_log(app)
    return root


def _text_of(message):
    if message.body:
        return message.body
    html = message.html or ''
    html = re.sub(r'(?is)<a [^>]*href="([^"]+)"[^>]*>(.*?)</a>', r'\2 (\1)', html)   # keep the links
    return re.sub(r'\n\s*\n+', '\n', re.sub(r'<[^>]+>', ' ', html)).strip()


def _connect_mail_log(app):
    from flask_mail import email_dispatched
    log = logging.getLogger('rat.mail')

    def on_mail(sender, message, **_):
        recipients = ', '.join(message.send_to) if message.send_to else '-'
        if sender.config.get('MAIL_SIMULATE'):
            log.info('SIMULATED e-mail (not sent) to %s | %s\n%s', recipients, message.subject,
                     _text_of(message)[:5000])
        else:
            log.info('E-mail sent to %s | %s', recipients, message.subject)

    # weak=False: the handler lives as long as the app
    email_dispatched.connect(on_mail, sender=app, weak=False)
