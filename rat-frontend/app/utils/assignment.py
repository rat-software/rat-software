"""
Assignment of items to study participants (used by views/assessment.py).

One rule decides which items of a study can be assessed (assessable()); the same rule is used when
items are assigned and when assigned items are checked before they are shown. (Before, the two
differed: items were assigned, then deleted by the check and assigned again - a redirect loop - or
silently dropped.)

Two study designs:
  group_by_query   a participant gets all assessable items of one query at a time (optionally at most
                   max_queries_per_participant queries); queries with the fewest participants first.
  otherwise        items one by one from all queries, the least assessed first (randomised among equals).
In both, limit_per_participant / max_results_per_participant caps the number of items per participant.

Balancing counts participants per query / per item who finished it or are working on it now. An
assignment that is still open after ASSESSMENT_HOLD_HOURS (default 3) no longer counts, so a
participant who dropped out does not block a query for everybody else; the participant keeps the
items and can still finish them later.
"""
import random
from collections import namedtuple
from datetime import datetime, timedelta

from flask import current_app
from sqlalchemy import and_, func, or_, select, union_all

from .. import db
from ..helpers import clean_filter_string
from ..models import (Answer, Participant, Query, RangeStudy, Result, ResultAi, ResultAiSource, ResultChatbot, ResultImage,
                      ResultSource, ResultType, Serp, Source)

ItemType = namedtuple('ItemType', 'key model fk relation text names')

# key: internal name; fk / relation: column and relationship on Answer; text: Answer.result_type_text;
# names: spellings in study.assessable_result_types_text
ITEM_TYPES = [
    ItemType('organic', Result, 'result_id', 'result', 'organic', frozenset({'organic'})),
    ItemType('ai', ResultAi, 'result_ai_id', 'result_ai', 'ai overview', frozenset({'ai overview', 'ai_overview'})),
    ItemType('chatbot', ResultChatbot, 'result_chatbot_id', 'result_chatbot', 'chatbot', frozenset({'chatbot'})),
    ItemType('serp', Serp, 'result_serp_id', 'result_serp', 'serp', frozenset({'serp'})),
    ItemType('ai_source', ResultAiSource, 'result_ai_source_id', 'result_ai_source', 'ai_source', frozenset({'ai_source'})),
    ItemType('image', ResultImage, 'result_image_id', 'result_image', 'image', frozenset({'image', 'image result'})),
]
BY_MODEL = {t.model: t for t in ITEM_TYPES}


def allowed_types(study):
    names = {n.strip().lower() for n in (study.assessable_result_types_text or '').split(',') if n.strip()}
    return [t for t in ITEM_TYPES if t.names & names]


def open_for_participants(study):
    """
    New participants may join: not archived, with questions and at least one item that can be assessed
    under the current settings (e.g. not while the pages of a non-live study are still being saved).
    """
    if study.status == 4 or not study.questions or not allowed_types(study):
        return False
    # like the invitation button: every needed page saved or given up for good (100 %); missing pages are
    # skipped, or opened live with "Also assess results whose page could not be saved"
    from .collection import collection_progress, needed_page_types
    c = collection_progress(study.id, only=needed_page_types(study, for_assessment_only=True))
    if c['needed'] and c['pages_total'] and c['pages_finished'] < c['pages_total']:
        return False
    return assessable_totals(study)[0] > 0


def item_type_of(answer):
    """(ItemType, item id) of an answer, or (None, None)."""
    for t in ITEM_TYPES:
        item_id = getattr(answer, t.fk)
        if item_id:
            return t, item_id
    return None, None


def hold_limit():
    hours = float(current_app.config.get('ASSESSMENT_HOLD_HOURS', 3) or 3)
    return datetime.now() - timedelta(hours=hours)


class StudyRules:
    """The filters of a study design, read once per request."""

    def __init__(self, study):
        self.study = study
        self.ranges = db.session.query(RangeStudy).filter_by(study=study.id).all()
        self.include = [clean_filter_string(f.url) for f in study.study_url_filters if f.include and f.url]
        self.exclude = [clean_filter_string(f.url) for f in study.study_url_filters if f.exclude and f.url]

    def _positions(self, column):
        conditions = []
        if self.study.result_count:
            conditions.append(column <= self.study.result_count)
        if self.ranges:
            conditions.append(or_(*[and_(column >= r.range_start, column <= r.range_end) for r in self.ranges]))
        return conditions

    def _captured(self, progress_column, source_relation=None):
        """Only pages saved with a screenshot are assessed: a page saved as HTML only (capture_status 'partial')
        loses its layout and pictures and is not shown to participants. With "Also assess results whose page could
        not be saved" it is opened live, like a page that failed. So is a page removed after the retention period
        (capture_status 'expired', app/utils/page_retention.py)."""
        if self.study.live_link_mode:
            return []
        if self.study.assess_failed:
            return [progress_column.in_([1, -1])]
        c = [progress_column == 1]
        if source_relation is not None:
            c.append(~source_relation.has(Source.capture_status.in_(['partial', 'expired'])))
        return c

    def conditions(self, t):
        """WHERE conditions (besides the study) for assessable items of one type."""
        m = t.model
        if t.key == 'organic':
            c = [m.normalized_url.isnot(None), m.normalized_url != '']
            if not self.study.live_link_mode:
                c.append(m.source_associations.any(and_(*self._captured(ResultSource.progress, ResultSource.source))))
            c += self._positions(m.position)
            if self.include:
                c.append(or_(*[m.normalized_url.contains(f) for f in self.include]))
            c += [~m.normalized_url.contains(f) for f in self.exclude]
            return c
        if t.key == 'ai_source':
            return self._captured(m.progress, m.source) + self._positions(m.position)
        if t.key == 'image':
            return self._captured(m.progress) + self._positions(m.position)
        return []

    def assessable(self, t):
        """Query of the ids of all assessable items of one type."""
        return select(t.model.id).where(t.model.study_id == self.study.id, *self.conditions(t))


def check_open_answers(study, participant, rules=None):
    """Open answers of a participant that are no longer assessable (e.g. the settings changed)."""
    rules = rules or StudyRules(study)
    open_answers = db.session.query(Answer).filter_by(participant_id=participant.id, study_id=study.id, status=0).order_by(Answer.id).all()
    by_type = {}
    for a in open_answers:
        t, item_id = item_type_of(a)
        if t:
            by_type.setdefault(t, set()).add(item_id)
    valid = {}
    for t, ids in by_type.items():
        stmt = rules.assessable(t).where(t.model.id.in_(ids))
        valid[t] = {row[0] for row in db.session.execute(stmt)}
    good, bad = [], []
    for a in open_answers:
        t, item_id = item_type_of(a)
        (good if t and item_id in valid.get(t, ()) else bad).append(a)
    return good, bad


def progress_rows(study, participant_id=None):
    """
    Assigned items per participant: {participant id: {(type key, item id): {'query', 'done', 'skipped'}}}.
    done: all answers of the item closed (assessed or skipped); skipped: all of them skipped.
    One query per item type for the whole study (or one participant).
    """
    out = {}
    for t in ITEM_TYPES:
        fk = getattr(Answer, t.fk)
        stmt = (select(Answer.participant_id, fk, t.model.query_id, func.min(Answer.status), func.max(Answer.status))
                .join(t.model, t.model.id == fk)
                .where(Answer.study_id == study.id))
        if participant_id is not None:
            stmt = stmt.where(Answer.participant_id == participant_id)
        stmt = stmt.group_by(Answer.participant_id, fk, t.model.query_id)
        for pid, item_id, query_id, lo, hi in db.session.execute(stmt):
            out.setdefault(pid, {})[(t.key, item_id)] = {'query': query_id, 'done': (lo or 0) != 0,
                                                         'skipped': lo == 2 and hi == 2}
    return out


def participant_progress(study, participant):
    """Items of a participant: {(type key, item id): {'query', 'done', 'skipped'}}."""
    return progress_rows(study, participant.id).get(participant.id, {})


def assessable_totals(study, rules=None):
    """(number of assessable items, number of queries that have assessable items) under the current settings."""
    rules = rules or StudyRules(study)
    items, queries = 0, set()
    for t in allowed_types(study):
        for _, query_id in db.session.execute(select(t.model.id, t.model.query_id)
                                              .where(t.model.study_id == study.id, *rules.conditions(t))):
            items += 1
            queries.add(query_id)
    return items, len(queries)


def summary(study, progress, totals):
    """
    The numbers shown to researchers and participants, from one rule:
    {'unit': 'queries' | 'items', 'all', 'open', 'closed', 'skipped'}.
    all = the participant's limit, but never more than there is to assess (and never less than done).
    """
    items, queries = totals
    if study.group_by_query:
        seen = {v['query'] for v in progress.values()}
        unfinished = {v['query'] for v in progress.values() if not v['done']}
        closed = len(seen - unfinished)
        limit = study.max_queries_per_participant if study.limit_by_query and (study.max_queries_per_participant or 0) > 0 else None
        total = max(min(limit, queries) if limit else queries, len(seen))
        return {'unit': 'queries', 'all': total, 'open': max(0, total - closed), 'closed': closed, 'skipped': 0}
    done = sum(1 for v in progress.values() if v['done'])
    skipped = sum(1 for v in progress.values() if v['skipped'])
    limit = study.max_results_per_participant if study.limit_per_participant and (study.max_results_per_participant or 0) > 0 else None
    total = max(min(limit, items) if limit else items, done)
    return {'unit': 'items', 'all': total, 'open': max(0, total - done), 'closed': done - skipped, 'skipped': skipped}


def _active(since):
    """
    Answers that count for balancing and for the ratings-per-item target: closed, or opened recently,
    and not from a participant the researcher excluded.
    """
    excluded = select(Participant.id).where(Participant.excluded.is_(True))
    return and_(or_(Answer.status.in_([1, 2]), Answer.created_at >= since), Answer.participant_id.notin_(excluded))


def item_participant_counts(study, t):
    """{item id: number of participants who did or are doing the item} for one item type."""
    fk = getattr(Answer, t.fk)
    stmt = (select(fk, func.count(func.distinct(Answer.participant_id)))
            .where(Answer.study_id == study.id, fk.isnot(None), _active(hold_limit()))
            .group_by(fk))
    return {i: n for i, n in db.session.execute(stmt)}


def _lock(model, item_id):
    """Row lock so two participants starting at the same moment do not get the same slot (PostgreSQL)."""
    return db.session.query(model).filter_by(id=item_id).with_for_update(skip_locked=True).first()


def duplicates_per_device(study):
    """True if an answer is copied only between results of the same device: every page is saved in the version of
    the device of the search, and the phone page of an address is another page than its desktop page. In Live Link
    mode participants open the live website on their own computer, the same page for both."""
    return not study.live_link_mode


def _copied_answers(study, participant, t, item):
    """Earlier answers of the participant for the same URL (duplicate filtering): {question id: (value, status)}."""
    if t.key == 'organic':
        url, column = item.normalized_url, Result.normalized_url
    elif t.key == 'ai_source':
        url, column = item.url, ResultAiSource.url
    elif t.key == 'image':
        url, column = item.image_url, ResultImage.image_url
    else:
        return {}
    if not url:
        return {}
    same = select(t.model.id).where(t.model.study_id == study.id, column == url)
    if not study.global_duplicate_filtering:
        same = same.where(t.model.query_id == item.query_id)
    if duplicates_per_device(study) and hasattr(t.model, 'device'):
        same = same.where(t.model.device == (item.device or 'desktop'))
    fk = getattr(Answer, t.fk)
    earlier = db.session.query(Answer).filter(Answer.participant_id == participant.id, fk.in_(same), Answer.status.in_([1, 2])).all()
    return {a.question_id: (a.value, a.status) for a in earlier}


def _add_answers(study, participant, t, item, type_ids):
    copied = _copied_answers(study, participant, t, item)
    for question in study.questions:
        value, status = copied.get(question.id, (None, 0))
        ans = Answer(study_id=study.id, question_id=question.id, participant_id=participant.id, status=status,
                     value=value, created_at=datetime.now(), resulttype=type_ids.get(t.text, 1), result_type_text=t.text)
        setattr(ans, t.relation, item)
        db.session.add(ans)


def items_done(progress):
    return sum(1 for v in progress.values() if v['done'])


def limits(study, progress):
    """(limit reached, items left) for the participant."""
    done = items_done(progress)
    queries = {v['query'] for v in progress.values()}
    reached = False
    if study.group_by_query and study.limit_by_query and (study.max_queries_per_participant or 0) > 0:
        reached = reached or len(queries) >= study.max_queries_per_participant
    items_left = None
    if study.limit_per_participant and (study.max_results_per_participant or 0) > 0:
        items_left = max(0, study.max_results_per_participant - done)
        reached = reached or items_left == 0
    return reached, items_left


def _pick(items, n):
    """
    Up to n of [(ItemType, item, ratings so far)]: fewest ratings first, the result types taking turns
    (random among equals). n None: all, in random order.
    """
    if n is None or n >= len(items):
        out = [(t, item) for t, item, _ in items]
        random.shuffle(out)
        return out
    groups = {}
    for t, item, count in items:
        groups.setdefault(t.key, []).append((count, random.random(), t, item))
    for g in groups.values():
        g.sort(key=lambda c: (c[0], c[1]))
    out = []
    while len(out) < n and any(groups.values()):
        # the type whose next result has the fewest ratings goes first in each round
        keys = sorted((k for k, g in groups.items() if g), key=lambda k: (groups[k][0][0], random.random()))
        for k in keys:
            if len(out) < n and groups[k]:
                _, _, t, item = groups[k].pop(0)
                out.append((t, item))
    return out


def _per_query(study):
    return study.max_items_per_query if (study.max_items_per_query or 0) > 0 else None


def _target(study):
    return study.ratings_per_item if (study.ratings_per_item or 0) > 0 else None


def candidates(study, participant, rules=None, progress=None):
    """
    What this participant could get next, best first:
      group_by_query: [query id, ...]   queries not seen yet that have assessable items
      otherwise:      [(ItemType, item id), ...]
    Fewest participants first (random among equals). With study.ratings_per_item, queries / items that
    already have that many ratings are left out. Empty when the participant's limit is reached.
    """
    rules = rules or StudyRules(study)
    progress = participant_progress(study, participant) if progress is None else progress
    reached, _ = limits(study, progress)
    types = allowed_types(study)
    if reached or not types:
        return []
    target = _target(study)
    if study.group_by_query:
        # a query is offered while it has results below the target; the queries whose results have the
        # fewest ratings come first, so ratings spread evenly over queries and over the results of a query
        seen = {v['query'] for v in progress.values()}
        lowest = {}
        for t in types:
            counts = item_participant_counts(study, t)
            for item_id, query_id in db.session.execute(
                    select(t.model.id, t.model.query_id).where(t.model.study_id == study.id, *rules.conditions(t))):
                if query_id is None or query_id in seen:
                    continue
                n = counts.get(item_id, 0)
                if target is None or n < target:
                    lowest[query_id] = min(n, lowest.get(query_id, n))
        out = list(lowest)
        random.shuffle(out)
        out.sort(key=lambda q: lowest[q])
        return out
    out = []
    for t in types:
        mine = {k[1] for k in progress if k[0] == t.key}
        counts = item_participant_counts(study, t)
        for (item_id,) in db.session.execute(rules.assessable(t)):
            n = counts.get(item_id, 0)
            if item_id not in mine and (target is None or n < target):
                out.append((n, random.random(), t, item_id))
    out.sort(key=lambda c: (c[0], c[1]))
    return [(t, item_id) for _, _, t, item_id in out]


def has_more(study, participant, rules=None):
    """True while the participant has open items or could get new ones (used before the panel completion link)."""
    progress = participant_progress(study, participant)
    if any(not v['done'] for v in progress.values()):
        return True
    return bool(candidates(study, participant, rules, progress))


def assign_next(study, participant, rules=None):
    """Assigns the next query (group_by_query) or item to a participant. Returns True if something was assigned."""
    rules = rules or StudyRules(study)
    progress = participant_progress(study, participant)
    _, items_left = limits(study, progress)
    types = allowed_types(study)
    todo = candidates(study, participant, rules, progress)
    if not todo:
        return False
    type_ids = {rt.name.strip().lower(): rt.id for rt in db.session.query(ResultType).all()}

    if study.group_by_query:
        for query_id in todo:
            if _lock(Query, query_id) is None:
                continue
            target = _target(study)
            items = []
            for t in types:
                stmt = rules.assessable(t).where(t.model.query_id == query_id)
                ids = [i for (i,) in db.session.execute(stmt)]
                if not ids:
                    continue
                counts = item_participant_counts(study, t)
                items += [(t, item, counts.get(item.id, 0))
                          for item in db.session.query(t.model).filter(t.model.id.in_(ids)).all()
                          if target is None or counts.get(item.id, 0) < target]
            if not items:
                db.session.commit()            # nothing to assess in this query: release the lock, try the next
                continue
            n = _per_query(study)
            if items_left is not None:
                n = items_left if n is None else min(n, items_left)
            items = _pick(items, n)
            for t, item in items:
                _add_answers(study, participant, t, item, type_ids)
            db.session.commit()
            return True
        return False

    for t, item_id in todo:
        item = _lock(t.model, item_id)
        if item is None:
            continue
        _add_answers(study, participant, t, item, type_ids)
        db.session.commit()
        return True
    return False
