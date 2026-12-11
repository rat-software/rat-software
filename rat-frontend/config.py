import os
from datetime import timedelta
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()


def _env(name, default):
    """A setting, or the default if it is missing OR empty: Docker hands "KEY=" from docker/web.env over as an
    empty value, which would otherwise replace the default (an empty e-mail sender, MAIL_PORT int('') ...)."""
    value = os.environ.get(name)
    return default if value is None or not value.strip() else value

class Config(object):
    """
    Central configuration class for the Flask application.
    All sensitive metrics and secrets are managed exclusively via the .env file.
    """

    # --- Core Application Security ---
    SECRET_KEY = os.environ.get('SECRET_KEY')                 # required, see app/__init__.py

    # --- Database Configuration ---
    SQLALCHEMY_DATABASE_URI = os.environ.get('SQLALCHEMY_DATABASE_URI')
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {'pool_pre_ping': True}

    # --- Environment Settings ---
    DEBUG = os.environ.get('DEBUG', 'False').lower() == 'true'
    # Local tests (rat-update-kit/start-local.ps1): changed templates are used at the next page load, without a
    # restart. Off on servers (templates are read once).
    TEMPLATES_AUTO_RELOAD = os.environ.get('TEMPLATES_AUTO_RELOAD', 'False').lower() == 'true'

    # --- URL Generation Settings ---
    #SERVER_NAME = os.environ.get('SERVER_NAME')
    APPLICATION_ROOT = '/'
    PREFERRED_URL_SCHEME = 'https'

    # --- Background report exports (export_worker.py) ---
    EXPORT_FOLDER = os.environ.get('EXPORT_FOLDER') or os.path.join(os.path.dirname(os.path.abspath(__file__)), 'exports')
    EXPORT_RETENTION_DAYS = int(_env('EXPORT_RETENTION_DAYS', 7))
    # Saved result pages are removed this many months after the last saved page or answer of a study, after a
    # notice by e-mail 30 and 7 days before; researchers can extend once (app/utils/page_retention.py).
    # 0 = keep them forever (the default).
    STORAGE_RETENTION_MONTHS = int(_env('STORAGE_RETENTION_MONTHS', 0))
    # The screenshot of a page only classifiers use (no study shows it to participants) is removed this many days
    # after it was saved; the HTML stays. Empty = never (the default); see app/utils/page_retention.py.
    STORAGE_STRIP_SCREENSHOTS_DAYS = _env('STORAGE_STRIP_SCREENSHOTS_DAYS', '')
    # Key file of the Google service account that writes the daily usage figures into a Google Sheet
    # (flask sync-analytics, views/dashboard.py). Without the file nothing is sent.
    # Docker: put it into docker/private/ on the live server only (docker/README.md, "Usage figures").
    GOOGLE_SERVICE_ACCOUNT_FILE = _env('GOOGLE_SERVICE_ACCOUNT_FILE', 'google-service-account.json')
    # Name of that Google Sheet (it must be shared with the service account's e-mail address as editor)
    RAT_ANALYTICS_SHEET = _env('RAT_ANALYTICS_SHEET', 'RAT Analytics Dashboard')
    # Query sampler studies: "auto" = offered while a backend reports Google Ads access (app/utils/services.py),
    # "on" = always, "off" = never
    QUERY_SAMPLER = _env('QUERY_SAMPLER', 'auto')
    # Assessment: an assigned query / item that is still open after this many hours no longer counts
    # when items are balanced between participants (drop-outs do not block it); see app/utils/assignment.py
    ASSESSMENT_HOLD_HOURS = float(_env('ASSESSMENT_HOLD_HOURS', 3))
    EXPORT_MIN_FREE_MB = int(_env('EXPORT_MIN_FREE_MB', 1024))
    # Days after the upload in which the backend saves result pages: the same value as "save_pages_days" in
    # rat-backend/config/config_sources.ini (default 14). Only used to tell researchers the deadline.
    SAVE_PAGES_DAYS = int(_env('SAVE_PAGES_DAYS', 14))
    # Public address of RAT for the link in the "export ready" mail, e.g. https://rat-software.org
    RAT_BASE_URL = os.environ.get('RAT_BASE_URL') or (
        f"https://{os.environ['SERVER_NAME']}" if os.environ.get('SERVER_NAME') else '')

    # --- Operator of this installation ---
    # Another institution that runs its own RAT sets its own: the privacy policy, legal notice and contact page
    # in the footer, and the address that gets the contact form and the users' feedback. The defaults are the
    # RAT project's (rat-software.org); check-setup warns if a server with another address still uses them.
    RAT_PRIVACY_URL = _env('RAT_PRIVACY_URL', 'https://rat-software.org/privacy/')
    RAT_IMPRINT_URL = _env('RAT_IMPRINT_URL', 'https://rat-software.org/imprint/')
    RAT_CONTACT_URL = _env('RAT_CONTACT_URL', 'https://rat-software.org/contact/')
    RAT_CONTACT_EMAIL = _env('RAT_CONTACT_EMAIL', 'contact@rat-software.org')

    # --- reCAPTCHA Configuration ---
    RECAPTCHA_PUBLIC_KEY = os.environ.get('RECAPTCHA_PUBLIC_KEY', '')
    RECAPTCHA_PRIVATE_KEY = os.environ.get('RECAPTCHA_PRIVATE_KEY', '')
    # Local tests only (set by rat-update-kit/start-local.ps1): the site keys belong to the server's domain, so on
    # 127.0.0.1 Google gives no answer ("The response parameter is missing"). check-setup fails if it is on elsewhere.
    RECAPTCHA_DISABLED = os.environ.get('RECAPTCHA_DISABLED', 'False').lower() == 'true'

    # --- Email Service (Resend / SMTP) ---
    RESEND_API_KEY = os.environ.get('RESEND_API_KEY', '')
    MAIL_SERVER = _env('MAIL_SERVER', 'smtp.resend.com')
    MAIL_PORT = int(_env('MAIL_PORT', 465))
    MAIL_USE_SSL = _env('MAIL_USE_SSL', 'True').lower() == 'true'
    # Mail servers on port 587 (STARTTLS, e.g. many university servers): MAIL_USE_SSL=False and MAIL_USE_TLS=True
    MAIL_USE_TLS = _env('MAIL_USE_TLS', 'False').lower() == 'true'
    MAIL_USERNAME = _env('MAIL_USERNAME', 'resend')
    MAIL_PASSWORD = os.environ.get('MAIL_PASSWORD', '')
    # Local tests without a mail server: send nothing, write every e-mail (with links) to the log
    # (rat-frontend/logs, see app/utils/rat_log.py)
    MAIL_SIMULATE = os.environ.get('MAIL_SIMULATE', 'False').lower() == 'true'
    if MAIL_SIMULATE:
        MAIL_SUPPRESS_SEND = True
    
    # --- Flask-Security-Too Configuration ---
    SECURITY_PASSWORD_SALT = os.environ.get('SECURITY_PASSWORD_SALT')   # required
    # old salt(s) while changing SECURITY_PASSWORD_SALT, comma-separated (app/utils/password_salt.py)
    SECURITY_PASSWORD_SALT_PREVIOUS = os.environ.get('SECURITY_PASSWORD_SALT_PREVIOUS', '')
    SECURITY_EMAIL_SENDER = _env('SECURITY_EMAIL_SENDER', 'noreply@yourdomain.com')
    # sender of every e-mail that names none itself (test server 2026-12-10: the check-setup test e-mail failed
    # with "does not specify a sender and a default sender has not been configured")
    MAIL_DEFAULT_SENDER = _env('MAIL_DEFAULT_SENDER', SECURITY_EMAIL_SENDER)
    # subjects of the account e-mails (texts: app/templates/security/email/*.html and *.txt)
    SECURITY_EMAIL_SUBJECT_REGISTER = 'RAT: please confirm your e-mail address'
    SECURITY_EMAIL_SUBJECT_CONFIRM = 'RAT: please confirm your e-mail address'
    SECURITY_EMAIL_SUBJECT_PASSWORD_RESET = 'RAT: reset your password'
    SECURITY_EMAIL_SUBJECT_PASSWORD_NOTICE = 'RAT: your password was reset'
    SECURITY_EMAIL_SUBJECT_PASSWORD_CHANGE_NOTICE = 'RAT: your password was changed'

    # Security Features
    SECURITY_REGISTERABLE = True
    SECURITY_CONFIRMABLE  = True
    SECURITY_RECOVERABLE  = True
    SECURITY_TRACKABLE    = True
    SECURITY_CHANGEABLE   = True

    # Templates & Redirects
    SECURITY_LOGIN_USER_TEMPLATE = 'security/login_user.html'
    SECURITY_POST_LOGIN_VIEW = '/'
    SECURITY_POST_LOGOUT_VIEW = '/'

    # --- Storage and File Management ---
    STORAGE_FOLDER = os.environ.get('STORAGE_FOLDER', '')
    API_UPLOAD_KEY = os.environ.get('API_UPLOAD_KEY', '')
    STORAGE_BASE_URL = os.environ.get('STORAGE_BASE_URL', '')

    # ==============================================================================
    # TRANSLATION & SYSTEM MESSAGES (No sensitive data here)
    # ==============================================================================
    SECURITY_MSG_CONFIRMATION_REQUEST = (
        'A confirmation email has just been sent to %(email)s. Please check your inbox.', 
        'info'
    )
    SECURITY_MSG_EMAIL_ALREADY_ASSOCIATED = (
        'The email address %(email)s is already registered in our system.', 
        'error'
    )
    SECURITY_MSG_EMAIL_CONFIRMED = (
        'Thank you! Your email address has been successfully confirmed. You can now log in.', 
        'success'
    )
    SECURITY_MSG_ALREADY_CONFIRMED = (
        'Your email address has already been confirmed.', 
        'info'
    )

    # --- Password Reset Messages ---
    SECURITY_MSG_PASSWORD_RESET_REQUEST = (
        'Instructions to reset your password have been sent to %(email)s.', 
        'info'
    )
    SECURITY_MSG_PASSWORD_RESET = (
        'You successfully changed your password.', 
        'success'
    )
    SECURITY_MSG_INVALID_RESET_PASSWORD_TOKEN = (
        'Invalid or expired password reset token.', 
        'error'
    )
    SECURITY_MSG_PASSWORD_IS_THE_SAME = (
        'Your new password must be different from your previous password.', 
        'error'
    )

    # --- Login Error Messages ---
    SECURITY_MSG_USER_DOES_NOT_EXIST = (
        'The specified user does not exist.', 
        'error'
    )
    SECURITY_MSG_INVALID_PASSWORD = (
        'Invalid password.', 
        'error'
    )
    SECURITY_MSG_UNCONFIRMED_ACCOUNT = (
        'Your email address requires confirmation before logging in. Please check your inbox.', 
        'error'
    )
    SECURITY_MSG_DISABLED_ACCOUNT = (
        'This account has been disabled.', 
        'error'
    )

    WTF_CSRF_TIME_LIMIT = None

    PERMANENT_SESSION_LIFETIME = timedelta(days=7)

    MAX_CONTENT_LENGTH = 1024 * 1024 * 1024  # 1 GB