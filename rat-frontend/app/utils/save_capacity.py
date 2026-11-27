"""
How fast the backend saves result pages, and whether the pages of a study will be saved in time.

The backend saves the pages of all studies in one queue: each run takes the first open page of every study, then
the second, ... (rat-backend/sources/libs/lib_db.py get_sources), so studies share the speed evenly. A page is given
up SAVE_PAGES_DAYS after its upload (default 14). With a very large upload (e.g. 100,000 results) on a server with
one backend, part of the pages would be given up: researchers are warned after the upload and on the study page,
super admins see the queue and the speed on the system status page.
"""
from datetime import datetime, timedelta

from flask import current_app
from sqlalchemy import and_, func, or_

from .. import db
from ..models import Result, ResultAiSource, ResultImage, ResultSource, Source, Study
from .collection import MAX_ATTEMPTS, needed_page_types, save_deadline

# speed over the last hours (pages saved or given up per hour, all backend servers together)
WINDOW_HOURS = 6
MIN_SAMPLE = 20                 # fewer pages in the window: the speed counts as not measured
TYPICAL_RATE = 300              # pages per hour of one backend server, used while nothing is measured
CACHE_SECONDS = 60              # the queue is counted over all studies: at most once a minute per process
_cache = {}


def _cached(key, compute):
    """compute() at most once per CACHE_SECONDS (not in tests, which change the data between calls)."""
    if current_app.config.get('TESTING'):
        return compute()
    now = datetime.now()
    hit = _cache.get(key)
    if hit and (now - hit[0]).total_seconds() < CACHE_SECONDS:
        return hit[1]
    value = compute()
    _cache[key] = (now, value)
    return value


def _days(days=None):
    return days if days is not None else current_app.config.get('SAVE_PAGES_DAYS', 14)


def _still_open(progress, counter):
    return or_(progress.is_(None), and_(progress.in_((0, 2)), func.coalesce(counter, 0) < MAX_ATTEMPTS))


def open_pages_by_study(days=None):
    """{study id: pages the backend still has to save}, like the backend's queue: studies without Live Link,
    only the page types a study needs, only results uploaded within the last `days`."""
    days = _days(days)
    return _cached(('queue', days), lambda: _open_pages_by_study(days))


def _open_pages_by_study(days):
    since = datetime.now() - timedelta(days=days)

    def recent(created):
        return or_(created.is_(None), created >= since)

    counts = {
        'organic': dict(db.session.query(Result.study_id, func.count(func.distinct(Result.id)))
                        .outerjoin(ResultSource, ResultSource.result_id == Result.id)
                        .filter(_still_open(ResultSource.progress, ResultSource.counter), recent(Result.created_at))
                        .group_by(Result.study_id).all()),
        'ai_source': dict(db.session.query(ResultAiSource.study_id, func.count(ResultAiSource.id))
                          .filter(_still_open(ResultAiSource.progress, ResultAiSource.counter),
                                  recent(ResultAiSource.created_at))
                          .group_by(ResultAiSource.study_id).all()),
        'image': dict(db.session.query(ResultImage.study_id, func.count(ResultImage.id))
                      .filter(_still_open(ResultImage.progress, ResultImage.counter), recent(ResultImage.created_at))
                      .group_by(ResultImage.study_id).all()),
    }
    ids = set().union(*(c.keys() for c in counts.values()))
    out = {}
    for study in Study.query.filter(Study.id.in_(ids), Study.live_link_mode.isnot(True)).all() if ids else []:
        n = sum(counts[t].get(study.id, 0) for t in needed_page_types(study))
        if n:
            out[study.id] = n
    return out


def save_rate(window_hours=WINDOW_HOURS, now=None):
    """Pages per hour the backend finished (saved or given up) while it was working in the last hours, or None if
    too few were finished to tell (backend idle or not running)."""
    if now is None:
        return _cached(('rate', window_hours), lambda: save_rate(window_hours, datetime.now()))
    n, first, last = db.session.query(func.count(Source.id), func.min(Source.created_at), func.max(Source.created_at)) \
        .filter(Source.created_at >= now - timedelta(hours=window_hours), Source.progress.in_((1, -1))).one()
    if not n or n < MIN_SAMPLE or not first or not last:
        return None
    hours = max((last - first).total_seconds() / 3600, 0.25)
    return n / hours


def save_estimate(study, days=None, by_study=None, rate=None, now=None):
    """
    For a study with pages still to save: {'open', 'queue', 'studies', 'rate', 'measured', 'hours', 'finish',
    'deadline', 'too_late'}; None if nothing is open. The study's last page is saved after about
    sum(min(open pages of each study, open pages of this study)) pages, because the queue serves the studies in turn.
    """
    days = _days(days)
    now = now or datetime.now()
    by_study = open_pages_by_study(days) if by_study is None else by_study
    own = by_study.get(study.id, 0)
    if not own:
        return None
    measured = save_rate() if rate is None else rate
    speed = measured or TYPICAL_RATE
    ahead = sum(min(n, own) for n in by_study.values())
    hours = ahead / speed
    open_deadline = save_deadline(study, days)          # deadline of the earliest open page
    deadline = open_deadline[0] if open_deadline else now + timedelta(days=days)
    finish = now + timedelta(hours=hours)
    return {'open': own, 'queue': sum(by_study.values()), 'studies': len(by_study), 'rate': round(speed),
            'measured': measured is not None, 'hours': hours, 'finish': finish, 'deadline': deadline,
            'too_late': finish > deadline}


def duration_text(hours):
    if hours < 1:
        return 'less than an hour'
    if hours < 36:
        return f'about {round(hours)} hour(s)'
    return f'about {round(hours / 24)} day(s)'


def warning_text(est, days=None):
    """The warning after an upload whose pages will not all be saved in time (None if they will)."""
    if not est or not est['too_late']:
        return None
    speed = (f"the backend's current speed (about {est['rate']} pages per hour)" if est['measured']
             else f"a typical speed of one backend server (about {est['rate']} pages per hour, not measured yet)")
    return (f"{est['open']} result page(s) of this study still have to be saved. At {speed} this takes "
            f"{duration_text(est['hours'])}, but pages are only saved within {_days(days)} days after the upload: "
            f"part of them would be given up. Ask the RAT administrators for more backend capacity, or upload the "
            f"results in smaller parts (one part after the other).")


def status_summary(now=None):
    """For the system status page: pages waiting, studies, speed and how long the queue takes."""
    by_study = open_pages_by_study()
    rate = save_rate(now=now)
    total = sum(by_study.values())
    biggest = max(by_study.values()) if by_study else 0
    return {'open': total, 'studies': len(by_study), 'rate': round(rate) if rate else None,
            'hours': (total / rate) if (rate and total) else None, 'biggest': biggest, 'days': _days()}
