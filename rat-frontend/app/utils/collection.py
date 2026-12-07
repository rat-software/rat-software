"""
Collection progress of a study: one definition for the study page (progress bar, study status) and
the analysis page ("Collection Status"), so both show the same number.

A study collects in two steps: the scraper fetches search result pages (Scraper rows, one per query
and search engine), then the pages of the results are saved (ResultSource for organic results,
ResultAiSource, ResultImage). A task is finished when it succeeded (progress 1) or failed for good
(progress -1 after MAX_ATTEMPTS attempts); failed tasks still being retried count as open.
"""
from sqlalchemy import and_, case, func, or_

from .. import db
from ..models import Result, ResultAiSource, ResultImage, ResultSource, Scraper, Source

MAX_ATTEMPTS = 3


# marker the backend sets on results whose page was not saved in time after the upload
EXPIRED = 'expired_14_days'

# Which result pages a study needs saved (the backend uses the same rule in lib_db.get_sources):
#   organic results, AI sources, images - if participants assess that type, or a chosen classifier
#   (or LLM task) works on it. AI Overviews, chatbot answers and SERP screenshots need no saved page.
#   Nothing chosen yet: nothing is saved (the study page says so). Live Link mode: nothing is saved.
PAGE_TYPES = ('organic', 'ai_source', 'image')
_ASSESS_NAMES = {'organic': 'organic', 'ai_source': 'ai_source', 'image': 'image', 'image result': 'image'}
_CLASSIFIER_NAMES = {'organic': 'organic', 'ai sources': 'ai_source', 'image': 'image'}


def needed_page_types(study, for_assessment_only=False):
    if study is None or study.live_link_mode:
        return set()
    names = {n.strip().lower() for n in (study.assessable_result_types_text or '').split(',') if n.strip()}
    need = {_ASSESS_NAMES[n] for n in names if n in _ASSESS_NAMES}
    if for_assessment_only:
        return need
    for clf in study.classifier or []:
        for rt in clf.resulttypes or []:
            key = _CLASSIFIER_NAMES.get((rt.name or '').strip().lower())
            if key:
                need.add(key)
    return need


def _finished(progress, counter):
    return case((or_(progress == 1, and_(progress == -1, counter >= MAX_ATTEMPTS)), 1), else_=0)


def _failed(progress, counter):
    return case((and_(progress == -1, counter >= MAX_ATTEMPTS), 1), else_=0)


def collection_progress(study_id, only=None):
    """
    {'total', 'finished', 'failed', 'percent', 'serp_total', 'serp_finished', 'pages_total', 'pages_finished',
     'needed'}: only the result types the study needs saved (needed_page_types) count.
    """
    from ..models import Study
    needed = needed_page_types(db.session.get(Study, study_id)) if only is None else set(only)
    serp_total, serp_done = db.session.query(
        func.count(Scraper.id), func.coalesce(func.sum(_finished(Scraper.progress, Scraper.counter)), 0)
    ).filter(Scraper.study_id == study_id).one()

    pages = []
    if 'organic' in needed:
        pages.append(db.session.query(func.count(ResultSource.id), func.coalesce(func.sum(_finished(ResultSource.progress, ResultSource.counter)), 0),
                                      func.coalesce(func.sum(_failed(ResultSource.progress, ResultSource.counter)), 0))
                     .join(Result, ResultSource.result_id == Result.id).filter(Result.study_id == study_id).one())
    if 'ai_source' in needed:
        pages.append(db.session.query(func.count(ResultAiSource.id), func.coalesce(func.sum(_finished(ResultAiSource.progress, ResultAiSource.counter)), 0),
                                      func.coalesce(func.sum(_failed(ResultAiSource.progress, ResultAiSource.counter)), 0))
                     .filter(ResultAiSource.study_id == study_id).one())
    if 'image' in needed:
        pages.append(db.session.query(func.count(ResultImage.id), func.coalesce(func.sum(_finished(ResultImage.progress, ResultImage.counter)), 0),
                                      func.coalesce(func.sum(_failed(ResultImage.progress, ResultImage.counter)), 0))
                     .filter(ResultImage.study_id == study_id).one())
    pages_total = sum(int(p[0] or 0) for p in pages)
    pages_done = sum(int(p[1] or 0) for p in pages)
    failed = sum(int(p[2] or 0) for p in pages)
    total = int(serp_total or 0) + pages_total
    finished = int(serp_done or 0) + pages_done
    return {'total': total, 'finished': finished, 'failed': failed,
            'percent': round(100 * finished / total) if total else 0,
            'serp_total': int(serp_total or 0), 'serp_finished': int(serp_done or 0),
            'pages_total': pages_total, 'pages_finished': pages_done, 'needed': needed}


def save_deadline(study, days=None):
    """
    (deadline, open pages) for the result pages of a study that are still to be saved, or None if none is open.
    The backend saves a page only up to `days` (SAVE_PAGES_DAYS, default 14) after its result was uploaded; the
    deadline is that of the earliest open result. Counts all page types, also those the study does not need yet,
    because choosing them later only helps before the deadline.
    """
    from datetime import timedelta
    from flask import current_app
    if study is None or study.live_link_mode:
        return None
    days = days if days is not None else current_app.config.get('SAVE_PAGES_DAYS', 14)

    def still_open(progress, counter):
        return or_(progress.is_(None), and_(progress.in_((0, 2)), func.coalesce(counter, 0) < MAX_ATTEMPTS))

    earliest, total = None, 0
    queries = [
        db.session.query(func.min(Result.created_at), func.count(func.distinct(Result.id)))
        .outerjoin(ResultSource, ResultSource.result_id == Result.id)
        .filter(Result.study_id == study.id, still_open(ResultSource.progress, ResultSource.counter)),
        db.session.query(func.min(ResultAiSource.created_at), func.count(ResultAiSource.id))
        .filter(ResultAiSource.study_id == study.id, still_open(ResultAiSource.progress, ResultAiSource.counter)),
        db.session.query(func.min(ResultImage.created_at), func.count(ResultImage.id))
        .filter(ResultImage.study_id == study.id, still_open(ResultImage.progress, ResultImage.counter)),
    ]
    for first, count in (q.one() for q in queries):
        if count:
            total += count
            first = first or study.created_at
            if first and (earliest is None or first < earliest):
                earliest = first
    if not total or earliest is None:
        return None
    return earliest + timedelta(days=days), total


def failed_sites(study, limit=5, html_only=False):
    """
    ([(website, failed pages), ...] for the `limit` websites with the most pages that could not be saved, number of
    further websites). Failures are seldom random (shops, news sites with bot protection, paywalls): the study page
    names them, so researchers see what leaving them out would remove. html_only: also pages saved without a
    screenshot (they are not assessed).
    """
    from collections import Counter
    from urllib.parse import urlparse

    def host(url):
        h = (urlparse(url or '').hostname or url or '?').lower()
        return h[4:] if h.startswith('www.') else h

    # one row per result (the same address can be a result of several queries or devices)
    rows = (db.session.query(Result.id, Result.url).join(ResultSource, ResultSource.result_id == Result.id)
            .filter(Result.study_id == study.id, ResultSource.progress == -1, ResultSource.counter >= MAX_ATTEMPTS)
            .distinct().all()
            + db.session.query(ResultAiSource.id, ResultAiSource.url).filter(
                ResultAiSource.study_id == study.id, ResultAiSource.progress == -1,
                ResultAiSource.counter >= MAX_ATTEMPTS).all()
            + db.session.query(ResultImage.id, ResultImage.source_url).filter(
                ResultImage.study_id == study.id, ResultImage.progress == -1,
                ResultImage.counter >= MAX_ATTEMPTS).all()
            )
    if html_only:
        rows += (db.session.query(Result.id, Result.url).join(ResultSource, ResultSource.result_id == Result.id)
                 .join(Source, Source.id == ResultSource.source_id)
                 .filter(Result.study_id == study.id, Source.capture_status == 'partial').distinct().all()
                 + db.session.query(ResultAiSource.id, ResultAiSource.url)
                 .join(Source, Source.id == ResultAiSource.source_id)
                 .filter(ResultAiSource.study_id == study.id, Source.capture_status == 'partial').all())
    counts = Counter(host(url) for _, url in rows)
    top = counts.most_common(limit)
    return top, max(0, len(counts) - len(top))


def pages_in_work(study, now=None):
    """
    (pages reserved by a running scraper (progress 2), minutes since the oldest sign of life among them).
    A scraper run reserves a batch and saves it one page after another, so most of these pages are waiting,
    not being saved. A page without a sign of life (still waiting in a long batch, or the backend was
    restarted) stays reserved until the reset job gives it back, at most about 20 minutes later (15 minutes
    without a sign of life, reset every 5 minutes); the study page says so.
    """
    from datetime import datetime
    now = now or datetime.now()
    rows = [
        db.session.query(func.count(ResultSource.id), func.min(ResultSource.created_at))
        .join(Result, ResultSource.result_id == Result.id)
        .filter(Result.study_id == study.id, ResultSource.progress == 2).one(),
        db.session.query(func.count(ResultAiSource.id), func.min(ResultAiSource.created_at))
        .filter(ResultAiSource.study_id == study.id, ResultAiSource.progress == 2).one(),
        db.session.query(func.count(ResultImage.id), func.min(ResultImage.created_at))
        .filter(ResultImage.study_id == study.id, ResultImage.progress == 2).one(),
    ]
    n = sum(int(c or 0) for c, _ in rows)
    oldest = min((t for c, t in rows if c and t), default=None)
    return n, (int((now - oldest).total_seconds() // 60) if oldest else 0)


def study_counts(study):
    """Number of items per type and of pages that failed for good (study page, classification progress)."""
    from ..models import ResultAi, ResultChatbot, Serp

    def count(model, *conditions):
        return db.session.query(func.count(model.id)).filter(model.study_id == study.id, *conditions).scalar() or 0

    def failed_for_good(progress, counter):
        return and_(progress == -1, counter >= MAX_ATTEMPTS)

    return {
        'organic': count(Result),
        'ai': count(ResultAi),
        'chatbot': count(ResultChatbot),
        'serp_files': count(Serp, Serp.file_path.isnot(None)),
        'ai_source': count(ResultAiSource),
        'image': count(ResultImage),
        'failed_organic': db.session.query(func.count(func.distinct(Result.id))).join(
            ResultSource, ResultSource.result_id == Result.id).filter(
            Result.study_id == study.id, failed_for_good(ResultSource.progress, ResultSource.counter)).scalar() or 0,
        'failed_ai_source': count(ResultAiSource, failed_for_good(ResultAiSource.progress, ResultAiSource.counter)),
        'failed_image': count(ResultImage, failed_for_good(ResultImage.progress, ResultImage.counter)),
        # given up by the backend because the result was uploaded too long ago (save_pages_days, default 14)
        'expired': (db.session.query(func.count(func.distinct(Result.id))).join(
            ResultSource, ResultSource.result_id == Result.id).filter(
            Result.study_id == study.id, ResultSource.progress == -1, ResultSource.job_server == EXPIRED).scalar() or 0)
            + count(ResultAiSource, ResultAiSource.progress == -1, ResultAiSource.job_server == EXPIRED)
            + count(ResultImage, ResultImage.progress == -1, ResultImage.job_server == EXPIRED),
    }


def classification_progress(study, n=None):
    """
    {'expected', 'finished', 'percent'} of the classifier runs of a study, None without classifiers.
    One run per classifier (or active LLM task) and item of its result types; items whose page failed
    for good count as done, results with an error count once the backend stopped retrying them.
    """
    import json
    from flask import current_app
    from sqlalchemy import text
    from ..models import ClassifierIndicator, ClassifierResult, ResultAi, ResultChatbot

    if not study.classifier:
        return None
    n = n or study_counts(study)
    expected = finished = 0
    for clf in study.classifier:
        if clf.name == 'universal_llm':
            active_indicators = []
            try:
                tasks = json.loads(study.llm_classifiers_json) if study.llm_classifiers_json else []
            except ValueError:
                tasks = []
                current_app.logger.warning('Study %s: LLM tasks are not valid JSON; progress not counted', study.id)
            for task in tasks:
                if not task.get('active', True):
                    continue
                if task.get('display_name'):
                    active_indicators.append(f"LLM_{task['display_name']}")
                tt = task.get('target_type', 'all') or 'all'
                if tt in ('all', 'organic'):
                    expected += n['organic']
                    finished += n['failed_organic']
                if tt in ('all', 'ai_source'):
                    expected += n['ai_source']
                    finished += n['failed_ai_source']
                if tt in ('all', 'ai_overview'):
                    expected += n['ai']
                if tt in ('all', 'chatbot'):
                    expected += n['chatbot']
                # images are not part of 'all': the LLM worker does not fetch result_image rows
                if tt == 'image':
                    expected += n['image']
                    finished += n['failed_image']
            if active_indicators:
                for model_class, fk_col in [
                    (Result, ClassifierIndicator.result_id),
                    (ResultAiSource, ClassifierIndicator.result_ai_source_id),
                    (ResultAi, ClassifierIndicator.result_ai_id),
                    (ResultChatbot, ClassifierIndicator.result_chatbot_id),
                    (ResultImage, ClassifierIndicator.result_image_id)
                ]:
                    finished += db.session.query(func.count(ClassifierIndicator.id)) \
                        .join(model_class, fk_col == model_class.id) \
                        .filter(model_class.study_id == study.id,
                                ClassifierIndicator.classifier_id == clf.id,
                                ClassifierIndicator.indicator.in_(active_indicators)).scalar() or 0
        else:
            allowed_types = [row[0] for row in db.session.execute(text("""
                SELECT LOWER(rt.name) FROM classifier_resulttype crt
                JOIN resulttype rt ON crt.resulttype = rt.id
                WHERE crt.classifier = :cid
            """), {'cid': clf.id}).fetchall()]
            if any('organic' in t or t == 'result' for t in allowed_types):
                expected += n['organic']
                finished += n['failed_organic']
            if any('source' in t or t == 'result_ai_source' for t in allowed_types):
                expected += n['ai_source']
                finished += n['failed_ai_source']
            if any('overview' in t or t in ['result_ai', 'ai'] for t in allowed_types):
                expected += n['ai']
            if any('chatbot' in t or t in ['result_chatbot', 'chatbot'] for t in allowed_types):
                expected += n['chatbot']
            if any('image' in t or t in ['result_image', 'image'] for t in allowed_types):
                expected += n['image']
                finished += n['failed_image']
            for model_class, fk_col in [
                (Result, ClassifierResult.result_id),
                (ResultAiSource, ClassifierResult.result_ai_source_id),
                (ResultAi, ClassifierResult.result_ai_id),
                (ResultChatbot, ClassifierResult.result_chatbot_id),
                (ResultImage, ClassifierResult.result_image_id)
            ]:
                finished += db.session.query(func.count(ClassifierResult.id)) \
                    .join(model_class, fk_col == model_class.id) \
                    .filter(
                        model_class.study_id == study.id,
                        ClassifierResult.classifier_id == clf.id,
                        or_(
                            ClassifierResult.value.notin_(['in process', 'source_failed', 'error', 'classifier_error', 'skipped_timeout']),
                            # permanent failure: the backend stops retrying after 3 attempts
                            and_(ClassifierResult.value.in_(['error', 'classifier_error', 'skipped_timeout']),
                                 func.coalesce(ClassifierResult.retry_count, 0) >= 3)
                        )).scalar() or 0
    percent = min(100, round(100 * finished / expected)) if expected else 0
    return {'expected': expected, 'finished': finished, 'percent': percent}
