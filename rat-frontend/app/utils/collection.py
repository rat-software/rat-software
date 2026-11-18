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
from ..models import Result, ResultAiSource, ResultImage, ResultSource, Scraper

MAX_ATTEMPTS = 3


def _finished(progress, counter):
    return case((or_(progress == 1, and_(progress == -1, counter >= MAX_ATTEMPTS)), 1), else_=0)


def _failed(progress, counter):
    return case((and_(progress == -1, counter >= MAX_ATTEMPTS), 1), else_=0)


def collection_progress(study_id):
    """{'total', 'finished', 'failed', 'percent', 'serp_total', 'serp_finished', 'pages_total', 'pages_finished'}"""
    serp_total, serp_done = db.session.query(
        func.count(Scraper.id), func.coalesce(func.sum(_finished(Scraper.progress, Scraper.counter)), 0)
    ).filter(Scraper.study_id == study_id).one()

    pages = [
        db.session.query(func.count(ResultSource.id), func.coalesce(func.sum(_finished(ResultSource.progress, ResultSource.counter)), 0),
                         func.coalesce(func.sum(_failed(ResultSource.progress, ResultSource.counter)), 0))
        .join(Result, ResultSource.result_id == Result.id).filter(Result.study_id == study_id).one(),
        db.session.query(func.count(ResultAiSource.id), func.coalesce(func.sum(_finished(ResultAiSource.progress, ResultAiSource.counter)), 0),
                         func.coalesce(func.sum(_failed(ResultAiSource.progress, ResultAiSource.counter)), 0))
        .filter(ResultAiSource.study_id == study_id).one(),
        db.session.query(func.count(ResultImage.id), func.coalesce(func.sum(_finished(ResultImage.progress, ResultImage.counter)), 0),
                         func.coalesce(func.sum(_failed(ResultImage.progress, ResultImage.counter)), 0))
        .filter(ResultImage.study_id == study_id).one(),
    ]
    pages_total = sum(int(p[0] or 0) for p in pages)
    pages_done = sum(int(p[1] or 0) for p in pages)
    failed = sum(int(p[2] or 0) for p in pages)
    total = int(serp_total or 0) + pages_total
    finished = int(serp_done or 0) + pages_done
    return {'total': total, 'finished': finished, 'failed': failed,
            'percent': round(100 * finished / total) if total else 0,
            'serp_total': int(serp_total or 0), 'serp_finished': int(serp_done or 0),
            'pages_total': pages_total, 'pages_finished': pages_done}
