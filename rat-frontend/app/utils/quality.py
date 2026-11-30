"""
Quality indicators per participant (shown on the participant list and in the export).

  seconds per item   median time between finishing one item and the next (the first item and
                     breaks over BREAK_SECONDS are left out). Flag "fast" when below
                     FAST_SHARE of the study's median or below FAST_SECONDS.
  same answer        for each choice question (yes/no, Likert, single and multiple choice): share of
                     the participant's most frequent answer. Flag "same answer" from SAME_SHARE with at
                     least MIN_ITEMS items.

The flags are hints for the researcher, not automatic exclusions; excluding is a decision of the
researcher (participant list), with a reason that goes into the export.
"""
from collections import Counter, defaultdict
from statistics import median

from sqlalchemy import select

from .. import db
from ..models import Answer, Participant, Question, QuestionType, participant_study
from .assignment import ITEM_TYPES

BREAK_SECONDS = 30 * 60
FAST_SHARE = 1 / 3
FAST_SECONDS = 2
SAME_SHARE = 0.9
MIN_ITEMS = 8
MIN_ITEMS_FOR_SPEED = 3
CHOICE_TYPES = ('true_false', 'likert_scale', 'multiple_choice', 'single_choice')


SMALL_SCREEN = 768             # px: narrower browser windows are usually phones


def _item_key(row):
    for t in ITEM_TYPES:
        value = getattr(row, t.fk)
        if value:
            return t.key, value
    return None


def participant_quality(study):
    """{participant id: {'items', 'seconds_per_item', 'same_answer_share', 'flags'}} for all participants of the study."""
    cols = [getattr(Answer, t.fk) for t in ITEM_TYPES]
    rows = db.session.execute(
        select(Answer.participant_id, Answer.question_id, Answer.value, Answer.status, Answer.created_at, *cols)
        .where(Answer.study_id == study.id, Answer.participant_id.isnot(None), Answer.status.in_([1, 2]))
    ).all()
    choice_questions = {q for (q,) in db.session.execute(
        select(Question.id).join(QuestionType, Question.questiontype_id == QuestionType.id)
        .where(Question.study_id == study.id, QuestionType.display.in_(CHOICE_TYPES)))}

    finished_at = defaultdict(dict)          # pid -> item -> time the item was finished
    choices = defaultdict(lambda: defaultdict(list))   # pid -> question -> values of assessed items
    for r in rows:
        key = _item_key(r)
        if key is None:
            continue
        if r.created_at and (key not in finished_at[r.participant_id] or r.created_at > finished_at[r.participant_id][key]):
            finished_at[r.participant_id][key] = r.created_at
        if r.status == 1 and r.question_id in choice_questions and r.value not in (None, ''):
            choices[r.participant_id][r.question_id].append(r.value)

    out = {}
    for pid in {r.participant_id for r in rows}:
        times = sorted(finished_at[pid].values())
        gaps = [(b - a).total_seconds() for a, b in zip(times, times[1:])]
        gaps = [g for g in gaps if 0 <= g <= BREAK_SECONDS]
        shares = [Counter(v).most_common(1)[0][1] / len(v) for v in choices[pid].values() if len(v) >= MIN_ITEMS]
        out[pid] = {
            'items': len(times),
            'seconds_per_item': round(median(gaps), 1) if len(times) >= MIN_ITEMS_FOR_SPEED and gaps else None,
            'same_answer_share': round(max(shares), 2) if shares else None,
            'flags': [],
        }

    excluded = {p.id for p in db.session.query(Participant.id).join(participant_study)
                .filter(participant_study.c.study == study.id, Participant.excluded.is_(True))}
    speeds = [q['seconds_per_item'] for pid, q in out.items() if q['seconds_per_item'] is not None and pid not in excluded]
    study_median = median(speeds) if speeds else None
    for q in out.values():
        s = q['seconds_per_item']
        if s is not None and (s < FAST_SECONDS or (study_median and s < FAST_SHARE * study_median)):
            q['flags'].append('fast')
        if q['same_answer_share'] is not None and q['same_answer_share'] >= SAME_SHARE:
            q['flags'].append('same answer')
    # studies are made for a computer or tablet (phones cannot join): a narrow window is worth a look
    small = {pid for (pid,) in db.session.query(Participant.id).join(participant_study)
             .filter(participant_study.c.study == study.id, Participant.screen_width < SMALL_SCREEN)}
    for pid in small & set(out):
        out[pid]['flags'].append('small screen')
    return out, study_median
