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
    db_log               RAT_DB_LOG                true
    db_log_level         RAT_DB_LOG_LEVEL          INFO
    db_log_retention_days RAT_DB_LOG_RETENTION_DAYS 30

Central log in the database: besides the file, every process writes its lines into the table
log_entry (DatabaseLogHandler), so the log page of the frontend shows all servers. The connection
comes from config/config_db.ini (the frontend passes its own database URI). If the database is
unreachable, the lines are only in the file; db_log=false switches this off.

Usage:

    from rat_logging import get_logger
    log = get_logger("sources")
    log.info("Scraping %s", url)
    log.warning("Timeout after %s s: %s", timeout, url)
    log.exception("Unexpected error")      # inside an except block, adds the traceback
"""
import atexit
import json
import logging
import os
import re
import socket
import sys
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone

BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(BACKEND_DIR, "config", "config_sources.ini")
CONFIG_DB_FILE = os.path.join(BACKEND_DIR, "config", "config_db.ini")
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


# --- Central log in the database ----------------------------------------------

def _utc_naive(timestamp):
    return datetime.fromtimestamp(timestamp, timezone.utc).replace(tzinfo=None)


class DatabaseLogHandler(logging.Handler):
    """
    Writes log records into the table log_entry (migration 0010 of the frontend), so that the log
    page shows the logs of all servers. The log file stays the fallback: this handler never blocks
    the process that logs and never raises.

    - emit() only puts the record into a bounded in-memory queue; a background thread writes
      batches every `flush_seconds`.
    - Database unreachable: the batch is kept and retried every 30 s. When the queue is full the
      oldest lines are dropped (they are in the log file); a warning with the number of dropped
      lines is written once the database is back.
    - Table missing (migration not run yet): database logging switches itself off for this process.
    - At exit the remaining lines are written (short-lived processes); a process created with fork
      starts with an empty queue and its own connection.
    - Rows older than `retention_days` are removed at most once an hour per process.

    connect: callable returning a new DB-API connection (psycopg2), used with %s placeholders.
    """

    INSERT = ("INSERT INTO log_entry (logged_at, level, component, server, pid, source, message, details) "
              "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)")
    MAX_MESSAGE = 20000
    RETRY_SECONDS = 30

    def __init__(self, connect, source, retention_days=30, flush_seconds=2.0, max_queue=10000, batch_size=500):
        super().__init__()
        self.connect = connect
        self.source = source
        self.retention_days = retention_days
        self.flush_seconds = flush_seconds
        self.max_queue = max_queue
        self.batch_size = batch_size
        self.disabled = False
        self._formatter = logging.Formatter()
        self._reset()
        atexit.register(self.flush_at_exit)

    def _reset(self):
        self._pid = os.getpid()
        self._queue = deque()
        self._qlock = threading.Lock()
        self._wlock = threading.Lock()          # one writer at a time (thread or exit)
        self._wake = threading.Event()
        self._thread = None
        self._conn = None
        self._dropped = 0
        self._retry_at = 0.0
        self._last_cleanup = 0.0

    # -- called by the logging framework ---------------------------------------
    def emit(self, record):
        if self.disabled:
            return
        try:
            if os.getpid() != self._pid:        # forked child: do not reuse the parent's queue or socket
                self._reset()
            row = self._row(record)
            with self._qlock:
                if len(self._queue) >= self.max_queue:
                    self._queue.popleft()
                    self._dropped += 1
                self._queue.append(row)
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._run, name="rat-db-log", daemon=True)
                self._thread.start()
        except Exception:
            self.handleError(record)

    def _row(self, record):
        text = record.getMessage()
        if record.exc_info:
            text += "\n" + self._formatter.formatException(record.exc_info)
        elif record.exc_text:
            text += "\n" + record.exc_text
        if record.stack_info:
            text += "\n" + record.stack_info
        text = mask_secrets(shorten_driver_errors(text))
        message, _, details = text.partition("\n")
        return (_utc_naive(record.created), record.levelname[:10], str(getattr(record, "component", record.name))[:60],
                str(getattr(record, "server", ""))[:120], record.process, self.source,
                message[:self.MAX_MESSAGE], details[:self.MAX_MESSAGE * 5] or None)

    # -- writing ---------------------------------------------------------------
    def _run(self):
        while not self.disabled:
            self._wake.wait(self.flush_seconds)
            self._wake.clear()
            self.write_pending()

    def write_pending(self, deadline=None):
        """Writes the queued lines (in batches). Returns True when the queue is empty afterwards."""
        with self._wlock:
            while not self.disabled:
                if time.time() < self._retry_at and deadline is None:
                    return False
                with self._qlock:
                    batch = [self._queue.popleft() for _ in range(min(self.batch_size, len(self._queue)))]
                    dropped, self._dropped = self._dropped, 0
                if not batch and not dropped:
                    return True
                extra = [(_utc_naive(time.time()), "WARNING", "logging", self._server(batch), os.getpid(), self.source,
                          f"{dropped} log line(s) were not written to the database (database unreachable or "
                          f"queue full); they are in the log file of this server.", None)] if dropped else []
                if not self._write(batch, extra, dropped):
                    return False
                if deadline is not None and time.time() > deadline:
                    return False

    @staticmethod
    def _server(batch):
        return batch[0][3] if batch else ""

    def _write(self, batch, extra, dropped):
        try:
            if self._conn is None:
                self._conn = self.connect()
            cur = self._conn.cursor()
            cur.executemany(self.INSERT, batch + extra)
            if self.retention_days > 0 and time.time() - self._last_cleanup > 3600:
                cur.execute("DELETE FROM log_entry WHERE logged_at < %s",
                            (_utc_naive(time.time()) - timedelta(days=self.retention_days),))
                self._last_cleanup = time.time()
            self._conn.commit()
            cur.close()
            return True
        except Exception as e:
            self._close()
            if getattr(e, "pgcode", None) == "42P01" or "log_entry" in str(e) and "does not exist" in str(e):
                self.disabled = True
                sys.stderr.write("RAT logging: table log_entry is missing (run 'flask --app app db upgrade' in "
                                 "rat-frontend); this process logs to its file only.\n")
                return False
            with self._qlock:                   # keep the lines for the next attempt, as far as there is room
                room = self.max_queue - len(self._queue)
                keep = batch[-room:] if room > 0 else []
                self._queue.extendleft(reversed(keep))
                self._dropped += dropped + len(batch) - len(keep)
            self._retry_at = time.time() + self.RETRY_SECONDS
            return False

    def _close(self):
        conn, self._conn = self._conn, None
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass

    def flush_at_exit(self):
        if self.disabled or os.getpid() != self._pid:
            return
        self._retry_at = 0.0
        try:
            self.write_pending(deadline=time.time() + 5)
        finally:
            self._close()

    def close(self):
        self.flush_at_exit()
        super().close()


def _db_connector(dsn=None):
    """
    Connection factory for DatabaseLogHandler: from a DSN (the frontend passes its
    SQLALCHEMY_DATABASE_URI) or from config/config_db.ini of the backend. None if neither is usable.
    """
    try:
        import psycopg2
    except ImportError:
        return None
    if dsn:
        if not dsn.startswith(("postgresql", "postgres")):
            return None
        dsn = re.sub(r"^postgres(ql)?\+\w+://", "postgresql://", dsn)
        return lambda: psycopg2.connect(dsn, connect_timeout=5, application_name="rat-log")
    try:
        with open(CONFIG_DB_FILE, encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        return None
    from rat_settings import with_overrides
    cfg = with_overrides(CONFIG_DB_FILE, cfg)
    if not cfg.get("database") or str(cfg.get("database")).startswith("your_"):
        return None
    return lambda: psycopg2.connect(**cfg, connect_timeout=5, application_name="rat-log")


def _truthy(value):
    return str(value).strip().lower() not in ("0", "false", "no", "off", "")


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


def setup_logging(force=False, prefix="rat-backend", log_dir=None, db_dsn=None):
    """
    Configure the shared 'rat' logger once per process.
    prefix / log_dir: the frontend writes <log_dir>/rat-frontend_YYYY-MM-DD.log with the same format
    (RAT_LOG_DIR still takes precedence, so both can share one directory on one server).
    db_dsn: database for the central log (default: config/config_db.ini); prefix is its "source".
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

    if _truthy(_setting(cfg, "db_log", "RAT_DB_LOG", "true")):
        connect = _db_connector(db_dsn)
        if connect is not None:
            try:
                db_retention = int(_setting(cfg, "db_log_retention_days", "RAT_DB_LOG_RETENTION_DAYS", 30))
            except (TypeError, ValueError):
                db_retention = 30
            db_handler = DatabaseLogHandler(connect, prefix, retention_days=db_retention)
            db_level = _level(_setting(cfg, "db_log_level", "RAT_DB_LOG_LEVEL", "INFO"), logging.INFO)
            db_handler.setLevel(db_level)
            root.setLevel(min(root.level, db_level))
            db_handler.addFilter(context)
            root.addHandler(db_handler)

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
