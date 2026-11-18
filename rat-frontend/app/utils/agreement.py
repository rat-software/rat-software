"""
Agreement between raters, for the analysis page and the export.

Between participants (per question): Krippendorff's alpha over all items rated by at least two
participants; works with any number of raters and missing ratings. Yes/no and single choice
questions are nominal, Likert scales and sliders interval. Excluded participants and skipped items
do not count. Text and multiple choice questions are left out.

LLM versus humans: an LLM task whose JSON answer has a field with the same categories as a question
(e.g. "stance": PRO / CONTRA / NEUTRAL and answer options PRO / CONTRA / NEUTRAL) is compared with the
majority answer of the participants per item: share of equal codes and Krippendorff's alpha (nominal).

Reading (Krippendorff 2004): alpha >= 0.80 reliable, 0.667-0.80 only for tentative conclusions, below
0.667 not reliable.
"""
import json
from collections import Counter, defaultdict

from sqlalchemy import select

from .. import db
from ..models import Answer, ClassifierIndicator, Option, Participant, Question, QuestionType
from .assignment import ITEM_TYPES

NOMINAL = ('true_false', 'single_choice')
INTERVAL = ('likert_scale', 'scale_number')
INDICATOR_FK = {'organic': 'result_id', 'ai': 'result_ai_id', 'ai_source': 'result_ai_source_id',
                'image': 'result_image_id', 'chatbot': 'result_chatbot_id'}


def krippendorff_alpha(units, metric='nominal'):
    """
    units: list of lists of values (one list per item, the values of its raters); items with fewer than
    two values are ignored. Returns (alpha or None, pairable values n).
    """
    units = [u for u in units if len(u) >= 2]
    if metric == 'interval':
        delta = lambda a, b: (a - b) ** 2
    else:
        delta = lambda a, b: 0.0 if a == b else 1.0
    total = Counter()
    observed = 0.0
    for u in units:
        counts = Counter(u)
        m = len(u)
        total.update(counts)
        observed += sum(nc * nk * delta(c, k) for c, nc in counts.items() for k, nk in counts.items()) / (m - 1)
    n = sum(total.values())
    if n < 2:
        return None, n
    expected = sum(nc * nk * delta(c, k) for c, nc in total.items() for k, nk in total.items()) / (n - 1)
    if expected == 0:
        return (1.0 if observed == 0 else None), n          # everybody always gave the same answer
    return round(1 - observed / expected, 3), n


def percent_agreement(units):
    """Share of agreeing pairs of raters (nominal)."""
    agree = pairs = 0
    for u in units:
        if len(u) < 2:
            continue
        counts = Counter(u)
        agree += sum(c * (c - 1) for c in counts.values())
        pairs += len(u) * (len(u) - 1)
    return round(agree / pairs, 3) if pairs else None


def reading(alpha):
    if alpha is None:
        return 'not computable'
    if alpha >= 0.8:
        return 'reliable'
    if alpha >= 0.667:
        return 'tentative'
    return 'not reliable'


def _human_ratings(study):
    """{question id: {item key: [values]}} of assessed items, without excluded participants."""
    cols = [getattr(Answer, t.fk) for t in ITEM_TYPES]
    excluded = select(Participant.id).where(Participant.excluded.is_(True))
    rows = db.session.execute(
        select(Answer.question_id, Answer.value, *cols)
        .where(Answer.study_id == study.id, Answer.status == 1, Answer.participant_id.isnot(None),
               Answer.participant_id.notin_(excluded), Answer.value.isnot(None), Answer.value != '')
    ).all()
    out = defaultdict(lambda: defaultdict(list))
    for r in rows:
        for t in ITEM_TYPES:
            item = getattr(r, t.fk)
            if item:
                out[r.question_id][(t.key, item)].append(r.value)
                break
    return out


def question_agreement(study):
    """One row per question: question, type, metric, items, ratings, alpha, percent, reading."""
    questions = db.session.query(Question, QuestionType.display).join(
        QuestionType, Question.questiontype_id == QuestionType.id).filter(Question.study_id == study.id) \
        .order_by(Question.position).all()
    ratings = _human_ratings(study)
    rows = []
    for q, display in questions:
        if display not in NOMINAL + INTERVAL:
            continue
        metric = 'interval' if display in INTERVAL else 'nominal'
        units = []
        for values in ratings.get(q.id, {}).values():
            if metric == 'interval':
                nums = []
                for v in values:
                    try:
                        nums.append(float(v))
                    except (TypeError, ValueError):
                        pass
                units.append(nums)
            else:
                units.append(list(values))
        multi = [u for u in units if len(u) >= 2]
        alpha, n = krippendorff_alpha(multi, metric)
        rows.append({'question': q.title, 'type': display, 'metric': metric, 'items': len(multi),
                     'ratings': sum(len(u) for u in multi), 'alpha': alpha,
                     'percent': percent_agreement(multi) if metric == 'nominal' else None,
                     'reading': reading(alpha) if multi else 'no item rated twice yet'})
    return rows


def _norm(v):
    return str(v).strip().lower()


def llm_agreement(study):
    """One row per (LLM task field, question) with matching categories: agreement of the LLM with the human majority."""
    from ..views.export import expected_llm_keys
    keys_by_task = expected_llm_keys(study.llm_classifiers_json)
    if not keys_by_task:
        return []
    ratings = _human_ratings(study)
    questions = db.session.query(Question, QuestionType.display).join(
        QuestionType, Question.questiontype_id == QuestionType.id).filter(
        Question.study_id == study.id, QuestionType.display.in_(NOMINAL)).all()
    options = defaultdict(dict)                      # question -> value -> label
    for o in db.session.query(Option).filter(Option.question_id.in_([q.id for q, _ in questions] or [-1])):
        options[o.question_id][str(o.value)] = o.label

    rows = []
    for task_name, keys in keys_by_task.items():
        llm = defaultdict(dict)                      # key -> item -> code
        indicators = db.session.query(ClassifierIndicator).filter(
            ClassifierIndicator.indicator == f'LLM_{task_name}',
            ClassifierIndicator.value.like('{%'))
        for ind in indicators:
            item = next(((tk, getattr(ind, fk)) for tk, fk in INDICATOR_FK.items() if getattr(ind, fk)), None)
            if item is None:
                continue
            try:
                parsed = json.loads(ind.value)
            except ValueError:
                continue
            for k, v in parsed.items():
                if k.lower() in keys and isinstance(v, (str, bool, int)):
                    llm[k.lower()][item] = _norm(v)
        for key, codes in llm.items():
            llm_values = set(codes.values())
            for q, _ in questions:
                human = ratings.get(q.id, {})
                to_code = lambda value: _norm(options[q.id].get(str(value), value))
                human_codes = {to_code(v) for vals in human.values() for v in vals}
                if not llm_values & human_codes:
                    continue                        # different categories: not comparable
                pairs = []
                for item, vals in human.items():
                    if item in codes:
                        majority = Counter(to_code(v) for v in vals).most_common()
                        if len(majority) > 1 and majority[0][1] == majority[1][1]:
                            continue                # tie between participants: no majority
                        pairs.append([majority[0][0], codes[item]])
                if not pairs:
                    continue
                alpha, _ = krippendorff_alpha(pairs, 'nominal')
                rows.append({'task': task_name, 'field': key, 'question': q.title, 'items': len(pairs),
                             'percent': round(sum(1 for a, b in pairs if a == b) / len(pairs), 3),
                             'alpha': alpha, 'reading': reading(alpha)})
    return rows
