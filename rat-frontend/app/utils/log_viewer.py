"""
Reading the RAT log files for the log page of super admins (views/logs.py).

Log files (rat-backend/rat_logging.py, app/utils/rat_log.py), one per component group and day:

    <dir>/rat-backend_2026-11-18.log      scraper, classifier, query sampler, controllers
    <dir>/rat-frontend_2026-11-18.log     web app, export worker, e-mails

    2026-11-18 14:32:05 | WARNING  | sources       | scraper-01 | pid 4711 | Timeout after 300 s: https://...
    Traceback (most recent call last):        <- continuation lines belong to the entry above
      ...

Directories: RAT_LOG_VIEW_DIRS (comma-separated) or, by default, the frontend's log directory and the
backend's log directory of this checkout. Backend logs of another server are not visible in the files.

Database: all processes on all servers also write into the table log_entry (rat_logging.DatabaseLogHandler);
read_db_day() reads it with the same filters. It is the default view when it has lines.
Only files named <prefix>_YYYY-MM-DD.log in these directories are ever read.
"""
import heapq
import json
import os
import re
from collections import Counter, deque
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, or_

from . import rat_log

FILE_RE = re.compile(r'^(?P<prefix>[A-Za-z0-9-]+)_(?P<date>\d{4}-\d{2}-\d{2})\.log$')
LINE_RE = re.compile(r'^(?P<time>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) \| (?P<level>[A-Z]+)\s* \| '
                     r'(?P<component>.*?)\s* \| (?P<server>.*?) \| pid (?P<pid>\d+) \| (?P<message>.*)$')
LEVELS = ['DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL']
MAX_BYTES_PER_FILE = 100 * 1024 * 1024      # larger files: only the end is read
DEFAULT_LIMIT = 500
MAX_LIMIT = 5000


def log_dirs():
    """Directories with log files (existing ones only, no duplicates)."""
    configured = os.environ.get('RAT_LOG_VIEW_DIRS', '')
    if configured.strip():
        candidates = [d.strip() for d in configured.split(',') if d.strip()]
    else:
        candidates = [os.environ.get('RAT_LOG_DIR') or rat_log.DEFAULT_LOG_DIR, _backend_log_dir()]
    seen, dirs = set(), []
    for d in candidates:
        path = os.path.abspath(d)
        if path not in seen and os.path.isdir(path):
            seen.add(path)
            dirs.append(path)
    return dirs


def _backend_log_dir():
    try:
        with open(os.path.join(rat_log.BACKEND_DIR, 'config', 'config_sources.ini'), encoding='utf-8') as f:
            configured = json.load(f).get('log_dir') or 'logs'
    except (OSError, ValueError):
        configured = 'logs'
    return configured if os.path.isabs(configured) else os.path.join(rat_log.BACKEND_DIR, configured)


def log_files():
    """All log files: list of dicts (name, path, prefix, date, size), newest day first."""
    files = []
    for d in log_dirs():
        try:
            names = os.listdir(d)
        except OSError:
            continue
        for name in names:
            m = FILE_RE.match(name)
            path = os.path.join(d, name)
            if m and os.path.isfile(path):
                files.append({'name': name, 'path': path, 'prefix': m.group('prefix'),
                              'date': m.group('date'), 'size': os.path.getsize(path)})
    files.sort(key=lambda f: (f['date'], f['prefix']), reverse=True)
    return files


def find_file(name):
    """The log file with this name, or None (only files listed by log_files())."""
    return next((f for f in log_files() if f['name'] == name), None)


def available_dates():
    return sorted({f['date'] for f in log_files()}, reverse=True)


def _entries(path, source):
    """Entries of one file in file order; continuation lines are added to the entry before them."""
    size = os.path.getsize(path)
    truncated = size > MAX_BYTES_PER_FILE
    with open(path, 'rb') as f:
        if truncated:
            f.seek(size - MAX_BYTES_PER_FILE)
            f.readline()                              # skip the partial line
        entry = None
        for raw in f:
            line = raw.decode('utf-8', errors='replace').rstrip('\r\n')
            m = LINE_RE.match(line)
            if m:
                if entry:
                    yield entry
                entry = m.groupdict()
                entry['source'] = source
                entry['details'] = []
            elif entry is not None:
                entry['details'].append(line)
            elif line.strip():                        # text before the first entry (e.g. cut by truncation)
                entry = {'time': '', 'level': 'INFO', 'component': '?', 'server': '', 'pid': '',
                         'message': line, 'source': source, 'details': []}
        if entry:
            yield entry
    if truncated:
        yield {'truncated': True, 'source': source}


class Filters:
    def __init__(self, level='', components=(), server='', text='', time_from='', time_to='', limit=DEFAULT_LIMIT):
        self.level = level if level in LEVELS else ''
        self.components = {c for c in components if c}
        self.server = server or ''
        self.text = (text or '').strip().lower()
        self.time_from = time_from if re.fullmatch(r'\d{2}:\d{2}', time_from or '') else ''
        self.time_to = time_to if re.fullmatch(r'\d{2}:\d{2}', time_to or '') else ''
        try:
            self.limit = max(1, min(int(limit), MAX_LIMIT))
        except (TypeError, ValueError):
            self.limit = DEFAULT_LIMIT

    def match(self, e):
        if self.level:
            level = e['level'] if e['level'] in LEVELS else 'INFO'
            if LEVELS.index(level) < LEVELS.index(self.level):
                return False
        if self.components and e['component'] not in self.components:
            return False
        if self.server and e['server'] != self.server:
            return False
        clock = e['time'][11:16]
        if self.time_from and clock and clock < self.time_from:
            return False
        if self.time_to and clock and clock > self.time_to:
            return False
        if self.text:
            haystack = (e['message'] + '\n' + '\n'.join(e['details'])).lower()
            if self.text not in haystack:
                return False
        return True


def read_day(date, sources, filters):
    """
    Entries of one day from the selected sources (file prefixes, e.g. rat-backend, rat-frontend),
    newest first, at most filters.limit. Also returns counts per level / component / server of all
    entries of that day (before filtering) and whether a file was too large to read completely.
    """
    files = [f for f in log_files() if f['date'] == date and (not sources or f['prefix'] in sources)]
    counts = {'level': Counter(), 'component': Counter(), 'server': Counter()}
    newest = []
    truncated, total, matched = [], 0, 0
    for f in files:
        keep = deque(maxlen=filters.limit)            # the last (newest) matches of this file
        for e in _entries(f['path'], f['prefix']):
            if e.get('truncated'):
                truncated.append(f['name'])
                continue
            total += 1
            counts['level'][e['level']] += 1
            counts['component'][e['component']] += 1
            if e['server']:
                counts['server'][e['server']] += 1
            if filters.match(e):
                matched += 1
                keep.append(e)
        newest.append(list(reversed(keep)))
    # merge the files (each newest first) by time
    entries = list(heapq.merge(*newest, key=lambda e: e['time'], reverse=True))[:filters.limit]
    return {'entries': entries, 'counts': counts, 'files': files, 'truncated': truncated,
            'total': total, 'matched': matched}


def today():
    return datetime.now().strftime('%Y-%m-%d')


# --- Central log in the database (table log_entry, all servers) -------------------------------------

def _utc(local_naive):
    """Local time of this server (naive) -> UTC (naive), as stored in log_entry.logged_at."""
    return local_naive.astimezone(timezone.utc).replace(tzinfo=None)


def _local(utc_naive):
    return utc_naive.replace(tzinfo=timezone.utc).astimezone().replace(tzinfo=None)


def db_available():
    """True if the table log_entry exists (migration 0010) and has at least one line."""
    from .. import db
    from ..models import LogEntry
    try:
        return db.session.query(LogEntry.id).limit(1).first() is not None
    except Exception:
        db.session.rollback()
        return False


def db_dates():
    """Days (local time of this server) from the oldest line in the database to today, newest first."""
    from .. import db
    from ..models import LogEntry
    oldest, newest = db.session.query(func.min(LogEntry.logged_at), func.max(LogEntry.logged_at)).one()
    if oldest is None:
        return []
    day, last = _local(oldest).date(), max(_local(newest).date(), datetime.now().date())
    out = []
    while day <= last:
        out.append(day.strftime('%Y-%m-%d'))
        day += timedelta(days=1)
    return list(reversed(out))


def db_sources():
    from .. import db
    from ..models import LogEntry
    return sorted(s for (s,) in db.session.query(LogEntry.source).distinct())


def _day_range(date):
    start = datetime.strptime(date, '%Y-%m-%d')
    return _utc(start), _utc(start + timedelta(days=1))


def _db_entry(row):
    return {'time': _local(row.logged_at).strftime('%Y-%m-%d %H:%M:%S'), 'level': row.level,
            'component': row.component, 'server': row.server, 'pid': row.pid if row.pid is not None else '',
            'message': row.message, 'source': row.source,
            'details': row.details.split('\n') if row.details else []}


def read_db_day(date, sources, filters):
    """Like read_day(), from the table log_entry (all servers that write into the database)."""
    from .. import db
    from ..models import LogEntry
    start, end = _day_range(date)
    base = db.session.query(LogEntry).filter(LogEntry.logged_at >= start, LogEntry.logged_at < end)
    if sources:
        base = base.filter(LogEntry.source.in_(sources))

    counts = {'level': Counter(), 'component': Counter(), 'server': Counter()}
    for key, column in (('level', LogEntry.level), ('component', LogEntry.component), ('server', LogEntry.server)):
        for value, n in base.with_entities(column, func.count()).group_by(column):
            if value or key != 'server':
                counts[key][value] += n
    total = sum(counts['level'].values())

    q = base
    if filters.level:
        q = q.filter(LogEntry.level.in_(LEVELS[LEVELS.index(filters.level):]))
    if filters.components:
        q = q.filter(LogEntry.component.in_(sorted(filters.components)))
    if filters.server:
        q = q.filter(LogEntry.server == filters.server)
    day = datetime.strptime(date, '%Y-%m-%d')
    if filters.time_from:
        h, m = map(int, filters.time_from.split(':'))
        q = q.filter(LogEntry.logged_at >= _utc(day.replace(hour=h, minute=m)))
    if filters.time_to:
        h, m = map(int, filters.time_to.split(':'))
        q = q.filter(LogEntry.logged_at < _utc(day.replace(hour=h, minute=m) + timedelta(minutes=1)))
    if filters.text:
        # "!" escapes the LIKE wildcards, so "%" and "_" in the search text are matched literally
        pattern = '%' + filters.text.replace('!', '!!').replace('%', '!%').replace('_', '!_') + '%'
        q = q.filter(or_(LogEntry.message.ilike(pattern, escape='!'), LogEntry.details.ilike(pattern, escape='!')))
    matched = q.count()
    rows = q.order_by(LogEntry.logged_at.desc(), LogEntry.id.desc()).limit(filters.limit).all()
    return {'entries': [_db_entry(r) for r in rows], 'counts': counts, 'files': [], 'truncated': [],
            'total': total, 'matched': matched}


def db_day_text(date, sources):
    """All lines of one day from the database in the format of the log files (for download)."""
    from .. import db
    from ..models import LogEntry
    start, end = _day_range(date)
    q = db.session.query(LogEntry).filter(LogEntry.logged_at >= start, LogEntry.logged_at < end)
    if sources:
        q = q.filter(LogEntry.source.in_(sources))
    for r in q.order_by(LogEntry.logged_at, LogEntry.id).yield_per(2000):
        e = _db_entry(r)
        line = f"{e['time']} | {e['level']:<8} | {e['component']:<13} | {e['server']} | pid {e['pid']} | {e['message']}\n"
        yield line + ''.join(d + '\n' for d in e['details'])
