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
