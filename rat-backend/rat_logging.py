"""
Central logging for all RAT backend components.

Every backend process (source scraper, classifier, query sampler, controllers,
reset jobs) writes to one shared, date-stamped log file:

    rat-backend/logs/rat-backend_YYYY-MM-DD.log

Each line carries time, level, component, server and process id:

    2026-11-11 14:32:05 | WARNING  | sources       | scraper-01 | pid 4711 | Timeout after 300 s: https://...

Many short-lived processes write at the same time. They only ever append
complete lines to the file of the current day, which is safe for concurrent
writers; there is no in-process rotation. Files older than the retention
period are removed when a process starts.

Settings (all optional) come from config/config_sources.ini, and environment
variables override them:

    config key           env variable              default
    log_level            RAT_LOG_LEVEL             INFO
    log_console_level    RAT_LOG_CONSOLE_LEVEL     WARNING
    log_dir              RAT_LOG_DIR               rat-backend/logs
    log_retention_days   RAT_LOG_RETENTION_DAYS    30
    job_server           RAT_SERVER_NAME           host name

Usage:

    from rat_logging import get_logger
    log = get_logger("sources")
    log.info("Scraping %s", url)
    log.warning("Timeout after %s s: %s", timeout, url)
    log.exception("Unexpected error")      # inside an except block, adds the traceback
"""
import json
import logging
import os
import re
import socket
import sys
import time
from datetime import datetime

BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(BACKEND_DIR, "config", "config_sources.ini")
ROOT_LOGGER_NAME = "rat"

_configured = False


def _read_config():
    try:
        with open(CONFIG_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _setting(cfg, key, env, default):
    value = os.environ.get(env)
    if value not in (None, ""):
        return value
    value = cfg.get(key)
    return default if value in (None, "") else value


def _level(value, default):
    if isinstance(value, int):
        return value
    return logging.getLevelNamesMapping().get(str(value).strip().upper(), default)


# --- Masking of credentials ---------------------------------------------------

_SECRET_PATTERNS = [
    # user:password@host (proxies, database URIs); the password part never contains "/"
    (re.compile(r"(?P<pre>(?:://|^|[\s'\"(=]))(?P<user>[^\s:/@'\"]+):(?P<pw>[^\s@'\"/]+)@"), r"\g<pre>\g<user>:***@"),
    (re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._\-]+"), "Bearer ***"),
    # key=value / "key": "value" for typical secret names
    (re.compile(r"(?i)(?P<k>(?:api[_-]?key|apikey|token|secret|password|passwd|authorization)[\"']?\s*[:=]\s*[\"']?)"
                r"(?!Bearer\b|\*\*\*)(?P<v>[^\s\"',;}]+)"), r"\g<k>***"),
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{8,}"), "sk-***"),
    (re.compile(r"\bre_[A-Za-z0-9_]{8,}"), "re_***"),
    (re.compile(r"GOCSPX-[A-Za-z0-9_\-]+"), "GOCSPX-***"),
    (re.compile(r"\b1//0[A-Za-z0-9_\-]{10,}"), "1//0***"),
]


def mask_secrets(text):
    """Replace credentials in a log message with ***."""
    for pattern, repl in _SECRET_PATTERNS:
        text = pattern.sub(repl, text)
    return text


_DRIVER_STACKTRACE = re.compile(r"\n\s*Stacktrace:\n(?:[ \t]+\S.*(?:\n|$))*")


def shorten_driver_errors(text):
    """
    Drop the native ChromeDriver stack trace ("Stacktrace:" followed by lines like
    'uc_driver!GetHandleVerifier [0x...]') that Selenium appends to every error
    message. It carries no information but buries the actual message.
    Python tracebacks (log.exception) are not affected.
    """
    return _DRIVER_STACKTRACE.sub("\n", text) if "Stacktrace:" in text else text


class _MaskingFormatter(logging.Formatter):
    def format(self, record):
        return mask_secrets(shorten_driver_errors(super().format(record)))


class _ContextFilter(logging.Filter):
    """Adds the component (first part below 'rat.') and the server name."""

    def __init__(self, server):
        super().__init__()
        self.server = server

    def filter(self, record):
        name = record.name
        record.component = name[len(ROOT_LOGGER_NAME) + 1:] if name.startswith(ROOT_LOGGER_NAME + ".") else name
        record.server = self.server
        return True


if os.name == "nt":
    import msvcrt

    def _lock(fd):
        os.lseek(fd, 0, os.SEEK_SET)
        while True:
            try:
                msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
                return
            except OSError:  # LK_LOCK gives up after ~10 s; keep waiting
                continue

    def _unlock(fd):
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
else:
    import fcntl

    def _lock(fd):
        fcntl.flock(fd, fcntl.LOCK_EX)

    def _unlock(fd):
        fcntl.flock(fd, fcntl.LOCK_UN)


class DailyFileHandler(logging.Handler):
    """
    Appends to <dir>/rat-backend_YYYY-MM-DD.log and switches file at midnight.

    Many backend processes write at the same time. Every record is written
    while holding an exclusive lock on <dir>/.rat-backend.lock, so lines of
    different processes never interleave or get lost (on Linux and Windows).
    """

    def __init__(self, directory, prefix="rat-backend"):
        super().__init__()
        self.directory = directory
        self.prefix = prefix
        self._date = None
        self._fd = None
        self._lock_fd = None

    def _path_for(self, date):
        return os.path.join(self.directory, f"{self.prefix}_{date}.log")

    def _open(self, date):
        os.makedirs(self.directory, exist_ok=True)
        if self._lock_fd is None:
            self._lock_fd = os.open(os.path.join(self.directory, f".{self.prefix}.lock"), os.O_RDWR | os.O_CREAT, 0o644)
        if self._fd is not None:
            os.close(self._fd)
        flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_BINARY", 0)
        self._fd = os.open(self._path_for(date), flags, 0o644)
        self._date = date

    def emit(self, record):
        try:
            data = (self.format(record) + "\n").encode("utf-8")
            date = datetime.now().strftime("%Y-%m-%d")
            if date != self._date or self._fd is None:
                self._open(date)
            _lock(self._lock_fd)
            try:
                view = memoryview(data)
                while view:
                    view = view[os.write(self._fd, view):]
            finally:
                _unlock(self._lock_fd)
        except Exception:
            self.handleError(record)

    def close(self):
        try:
            for fd in (self._fd, self._lock_fd):
                if fd is not None:
                    os.close(fd)
            self._fd = self._lock_fd = None
        finally:
            super().close()


def _remove_old_logs(directory, prefix, days):
    if days <= 0:
        return
    limit = time.time() - days * 86400
    try:
        for name in os.listdir(directory):
            if name.startswith(prefix + "_") and name.endswith(".log"):
                path = os.path.join(directory, name)
                if os.path.getmtime(path) < limit:
                    os.remove(path)
    except OSError:
        pass  # another process may be cleaning up at the same time


def setup_logging(force=False, prefix="rat-backend", log_dir=None):
    """
    Configure the shared 'rat' logger once per process.
    prefix / log_dir: the frontend writes <log_dir>/rat-frontend_YYYY-MM-DD.log with the same format
    (RAT_LOG_DIR still takes precedence, so both can share one directory on one server).
    """
    global _configured
    if _configured and not force:
        return logging.getLogger(ROOT_LOGGER_NAME)

    cfg = _read_config()
    level = _level(_setting(cfg, "log_level", "RAT_LOG_LEVEL", "INFO"), logging.INFO)
    console_level = _level(_setting(cfg, "log_console_level", "RAT_LOG_CONSOLE_LEVEL", "WARNING"), logging.WARNING)
    if log_dir is not None:
        cfg = dict(cfg, log_dir=log_dir)
    log_dir = _setting(cfg, "log_dir", "RAT_LOG_DIR", os.path.join(BACKEND_DIR, "logs"))
    if not os.path.isabs(log_dir):
        log_dir = os.path.join(BACKEND_DIR, log_dir)
    try:
        retention = int(_setting(cfg, "log_retention_days", "RAT_LOG_RETENTION_DAYS", 30))
    except (TypeError, ValueError):
        retention = 30
    server = str(_setting(cfg, "job_server", "RAT_SERVER_NAME", socket.gethostname()))

    root = logging.getLogger(ROOT_LOGGER_NAME)
    for h in list(root.handlers):
        root.removeHandler(h)
        h.close()
    root.setLevel(min(level, console_level))
    root.propagate = False

    fmt = _MaskingFormatter("%(asctime)s | %(levelname)-8s | %(component)-13s | %(server)s | pid %(process)d | %(message)s",
                            datefmt="%Y-%m-%d %H:%M:%S")
    context = _ContextFilter(server)

    file_handler = DailyFileHandler(log_dir, prefix)
    file_handler.setLevel(level)
    file_handler.setFormatter(fmt)
    file_handler.addFilter(context)
    root.addHandler(file_handler)

    console = logging.StreamHandler(sys.stderr)
    console.setLevel(console_level)
    console.setFormatter(fmt)
    console.addFilter(context)
    root.addHandler(console)

    _remove_old_logs(log_dir, prefix, retention)

    # Uncaught exceptions end up in the log instead of only on the terminal.
    previous_hook = sys.excepthook

    def _log_uncaught(exc_type, exc, tb):
        if issubclass(exc_type, KeyboardInterrupt):
            previous_hook(exc_type, exc, tb)
            return
        root.critical("Uncaught exception", exc_info=(exc_type, exc, tb))
        # The console handler already shows CRITICAL records with the traceback;
        # Python's default hook would print the same traceback a second time.
        if previous_hook is not sys.__excepthook__:
            previous_hook(exc_type, exc, tb)

    sys.excepthook = _log_uncaught
    _configured = True
    return root


def get_logger(component):
    """Return the logger for a component, e.g. 'sources', 'classifier', 'query_sampler'."""
    setup_logging()
    return logging.getLogger(f"{ROOT_LOGGER_NAME}.{component}")
