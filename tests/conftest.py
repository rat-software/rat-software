"""
Shared test setup.

Backend modules write to the central log (rat-backend/rat_logging.py). During
tests that log goes to a temporary directory instead of rat-backend/logs, and
nothing is printed to the console.
"""
import os
import tempfile

os.environ.setdefault("RAT_LOG_DIR", tempfile.mkdtemp(prefix="rat-test-logs-"))
os.environ.setdefault("RAT_LOG_CONSOLE_LEVEL", "CRITICAL")
# no log lines into a real database (rat-backend/config/config_db.ini may point to one)
os.environ.setdefault("RAT_DB_LOG", "false")


# No test may send real e-mails (rat-frontend/.env may contain a working mail key):
# every SMTP connection fails loudly.
import smtplib  # noqa: E402


class _NoSmtp:
    def __init__(self, *args, **kwargs):
        raise RuntimeError('Tests must not send e-mails (SMTP connection blocked in tests/conftest.py)')


smtplib.SMTP = _NoSmtp
smtplib.SMTP_SSL = _NoSmtp
