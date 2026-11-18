"""
Frontend log and mail simulation (app/utils/rat_log.py): every e-mail is logged; with
MAIL_SIMULATE the complete e-mail (with links) goes to the log instead of a mail server.
"""
import glob
import os

from flask_mail import Message

from app import mail


def _log_text():
    files = glob.glob(os.path.join(os.environ['RAT_LOG_DIR'], 'rat-frontend_*.log'))
    assert files, 'no frontend log file'
    return ''.join(open(f, encoding='utf-8').read() for f in files)


def test_simulated_mail_is_written_to_the_log(app):
    app.config['MAIL_SIMULATE'] = True
    try:
        with app.app_context():
            mail.send(Message('Your export is ready', sender='rat@example.com', recipients=['researcher@example.com'],
                              html='<p>Download: <a href="http://127.0.0.1:5000/export/7/download">here</a></p>'))
    finally:
        app.config['MAIL_SIMULATE'] = False
    text = _log_text()
    assert 'SIMULATED e-mail (not sent) to researcher@example.com | Your export is ready' in text
    assert 'http://127.0.0.1:5000/export/7/download' in text


def test_sent_mail_is_logged_without_its_content(app):
    with app.app_context():
        mail.send(Message('Reset instructions', sender='rat@example.com', recipients=['someone@example.com'],
                          body='secret reset link https://rat.example.org/reset/abc'))
    text = _log_text()
    assert '| mail          |' in text
    assert 'E-mail sent to someone@example.com | Reset instructions' in text
    assert 'reset/abc' not in text


def test_app_errors_go_to_the_frontend_log(app):
    app.logger.error('frontend log check 4711')
    assert 'frontend log check 4711' in _log_text()
