"""
One format for all question sets of a study: the main questions (assessment page, tables question/option) and the
pre- and post-survey (JSON in the study). The shared editor on the study page reads and writes this format:

    {"id": "...", "title": "...", "type": "single_choice", "mandatory": true,
     "options": [{"value": "1", "label": "Yes"}, ...],                       # choice types
     "min": "1", "max": "5", "step": "1", "min_label": "...", "max_label": "...",   # sliding scale
     "orientation": "horizontal"}                                            # rating scale, surveys only

Storage stays as it was, so answers, analysis and exports keep working:
- main questions: one row in `question` per question, answer options and slider settings in `option`
  (slider: labels start/stop/step/start_text/stop_text); the single-choice type is stored as `true_false`;
  answers in `answer` hold the option value (multiple choice: values joined by commas).
- surveys: the list above as JSON in study.pre_survey_json / post_survey_json; answers per participant by question id.

Once a question has answers, its type and stored values (answer option values, slider range) cannot change any more,
only the wording and the labels: otherwise stored answers would change their meaning (analysis, agreement, export).
Deleting an answered question needs an explicit confirmation and deletes its answers.

Required answers: on the assessment page text questions are optional and all others must be answered (fixed, so
no rating is forgotten by accident). Surveys have a switch per question; new questions start with the same rule.
"""
import json
import random
import string

from .. import db
from ..models import Answer, Option, Participant, Question, QuestionType, Study, participant_study

TEXT_TYPES = ('short_text', 'long_text')
CHOICE_TYPES = ('single_choice', 'multiple_choice', 'likert_scale')
TYPES = TEXT_TYPES + CHOICE_TYPES + ('scale_number', 'heading')
MAIN_TYPES = TEXT_TYPES + CHOICE_TYPES + ('scale_number',)          # the assessment page shows no headings
KINDS = ('main', 'pre', 'post')
MAX_CHARS = 200_000
MAX_QUESTIONS = 200

# editor type <-> questiontype.display of the main questions
TO_DB_TYPE = {'single_choice': 'true_false'}
FROM_DB_TYPE = {'true_false': 'single_choice'}
SLIDER_DB = (('min', 'start'), ('max', 'stop'), ('step', 'step'), ('min_label', 'start_text'), ('max_label', 'stop_text'))


def default_required(qtype):
    """Text answers optional, everything else required (the rule of the assessment page)."""
    return qtype not in TEXT_TYPES and qtype != 'heading'


def new_id(kind):
    return 'q_' + kind + '_' + ''.join(random.choices(string.ascii_lowercase + string.digits, k=9))


def _text(value):
    return str(value if value is not None else '').strip()


def _number(value, what, i):
    try:
        return float(_text(value))
    except ValueError:
        raise ValueError(f'Question {i}: {what} of the slider must be a number.')


def clean(questions, kind, stored=None):
    """
    The questions as stored (checked and tidied), raises ValueError with a reason a researcher understands.
    Questions without text are refused (the editor leaves empty cards out before saving).
    stored: {id: question as stored}; answer options or slider settings that are unchanged are not checked again
    (questions from older RAT versions, e.g. a single choice without options, must not block saving).
    """
    if not isinstance(questions, list):
        raise ValueError('The questionnaire must be a list of questions.')
    if len(questions) > MAX_QUESTIONS:
        raise ValueError(f'At most {MAX_QUESTIONS} questions are possible.')
    allowed = MAIN_TYPES if kind == 'main' else TYPES
    out, seen = [], set()
    stored = stored or {}
    for i, q in enumerate(questions, 1):
        if not isinstance(q, dict) or not _text(q.get('title')):
            raise ValueError(f'Question {i} has no text.')
        qtype = q.get('type')
        if qtype not in TYPES:
            raise ValueError(f'Question {i} has an unknown type.')
        if qtype not in allowed:
            raise ValueError(f'Question {i}: headings are only possible in the surveys.')
        qid = _text(q.get('id')) or new_id(kind)
        if qid in seen:
            raise ValueError(f'Question {i} has the same id as another question.')
        seen.add(qid)
        c = {'id': qid, 'title': _text(q.get('title')), 'type': qtype}
        if kind == 'main':
            c['mandatory'] = default_required(qtype)            # fixed on the assessment page
        elif qtype != 'heading':
            c['mandatory'] = bool(q['mandatory']) if 'mandatory' in q else default_required(qtype)
        if qtype in CHOICE_TYPES:
            opts = []
            for o in q.get('options') or []:
                if not isinstance(o, dict):
                    continue
                v, l = _text(o.get('value')), _text(o.get('label'))
                if v or l:
                    opts.append({'value': v, 'label': l})
            unchanged = _same_options(opts, stored.get(qid))
            if len(opts) < 2 and not unchanged:
                raise ValueError(f'Question {i} needs at least two answer options.')
            if any(not o['value'] or not o['label'] for o in opts) and not unchanged:
                raise ValueError(f'Question {i}: every answer option needs a value and a label.')
            values = [o['value'] for o in opts]
            if len(set(values)) != len(values) and not unchanged:
                raise ValueError(f'Question {i}: two answer options have the same value.')
            if qtype == 'multiple_choice' and any(',' in v for v in values) and not unchanged:
                raise ValueError(f'Question {i}: values of multiple choice options cannot contain commas.')
            c['options'] = opts
            if qtype == 'likert_scale' and kind != 'main':
                c['orientation'] = 'vertical' if q.get('orientation') == 'vertical' else 'horizontal'
        elif qtype == 'scale_number' and qid in stored and all(
                _as_number(q.get(k)) == _as_number(stored[qid].get(k)) for k in ('min', 'max', 'step')):
            c.update({k: _text(q.get(k)) for k in ('min', 'max', 'step', 'min_label', 'max_label')})
        elif qtype == 'scale_number':
            lo, hi, step = (_number(q.get(k, d), w, i) for k, d, w in
                            (('min', '1', 'the start'), ('max', '5', 'the end'), ('step', '1', 'the step')))
            if hi <= lo:
                raise ValueError(f'Question {i}: the end of the slider must be larger than the start.')
            if step <= 0:
                raise ValueError(f'Question {i}: the step of the slider must be larger than 0.')
            c.update({'min': _text(q.get('min', '1')), 'max': _text(q.get('max', '5')), 'step': _text(q.get('step', '1')),
                      'min_label': _text(q.get('min_label')), 'max_label': _text(q.get('max_label'))})
        out.append(c)
    return out


def from_text(value, kind):
    """A stored or uploaded JSON text -> checked list ('' / '[]' -> [])."""
    value = (value or '').strip()
    if not value or value == '[]':
        return []
    if len(value) > MAX_CHARS:
        raise ValueError('The questionnaire is too large.')
    try:
        data = json.loads(value)
    except ValueError:
        raise ValueError('The questionnaire is not valid JSON.')
    return clean(data, kind)


# ---------------------------------------------------------------- reading

def main_questions(study):
    """The main questions of a study in the shared format (id = database id as text), in their order."""
    out = []
    for q in sorted(study.questions, key=lambda q: (q.position or 0, q.id)):
        display = q.questiontype.display if q.questiontype else 'short_text'
        qtype = FROM_DB_TYPE.get(display, display)
        item = {'id': str(q.id), 'title': q.title or '', 'type': qtype, 'mandatory': default_required(qtype)}
        options = sorted(q.options, key=lambda o: (o.position or 0, o.id))
        if qtype in CHOICE_TYPES:
            item['options'] = [{'value': o.value or '', 'label': o.label or ''} for o in options]
        elif qtype == 'scale_number':
            by_label = {o.label: o.value for o in options}
            for key, db_key in SLIDER_DB:
                item[key] = by_label.get(db_key, '') or ''
        out.append(item)
    return out


class StoredSurveyError(ValueError):
    """The stored survey cannot be read: the editor must not show it as empty (saving would overwrite it)."""


def survey_questions(study, kind, strict=False):
    """The stored survey as a list; strict: raise StoredSurveyError instead of returning [] for unreadable JSON."""
    raw = study.pre_survey_json if kind == 'pre' else study.post_survey_json
    try:
        data = json.loads(raw) if raw and raw.strip() else []
    except ValueError:
        data = None
    if not isinstance(data, list) or not all(isinstance(q, dict) for q in data):
        if strict:
            raise StoredSurveyError(f'The stored {kind}-survey of this study cannot be read (no valid list of '
                                    f'questions). It was left unchanged; export it from the database to repair it.')
        return []
    return data


def questions_of(study, kind):
    return main_questions(study) if kind == 'main' else survey_questions(study, kind, strict=True)


def answer_counts(study, kind):
    """{question id: number of given answers} (main: finished ratings; surveys: participants who answered)."""
    if kind == 'main':
        rows = (db.session.query(Answer.question_id, db.func.count(Answer.id))
                .join(Question, Answer.question_id == Question.id)
                .filter(Question.study_id == study.id, Answer.status == 1).group_by(Answer.question_id).all())
        return {str(qid): n for qid, n in rows}
    column = Participant.pre_survey_answers if kind == 'pre' else Participant.post_survey_answers
    counts = {}
    rows = (db.session.query(column).join(participant_study, participant_study.c.participant == Participant.id)
            .filter(participant_study.c.study == study.id, column.isnot(None)).all())
    for (raw,) in rows:
        try:
            given = json.loads(raw).get(str(study.id)) or {}
        except (ValueError, AttributeError):
            continue
        for qid, value in given.items():
            if value not in (None, '', []):
                counts[qid] = counts.get(qid, 0) + 1
    return counts


def participants_started(study):
    """Participants have already been handed results (open or finished) for the main questions."""
    return db.session.query(Answer.id).join(Question, Answer.question_id == Question.id) \
        .filter(Question.study_id == study.id).first() is not None


# ---------------------------------------------------------------- answered questions stay comparable

def _fixed_part(q):
    """What may not change once a question has answers."""
    if q['type'] in CHOICE_TYPES:
        return q['type'], tuple(sorted(o['value'] for o in q['options']))
    if q['type'] == 'scale_number':
        return q['type'], tuple(_as_number(q.get(k)) for k in ('min', 'max', 'step'))
    return q['type'], None


def _as_number(value):
    """1, '1' and '1.0' are the same slider setting; an empty setting stays empty."""
    try:
        return float(_text(value))
    except ValueError:
        return _text(value)


def _same_options(new, stored_question):
    """The answer options as stored (values and labels compared as text: older surveys stored numbers)."""
    old = (stored_question or {}).get('options')
    if not isinstance(old, list):
        return False
    old = [{'value': _text(o.get('value')), 'label': _text(o.get('label'))} for o in old
           if isinstance(o, dict) and (_text(o.get('value')) or _text(o.get('label')))]
    return old == new


def check_answered(old, new, counts, delete_answered=False):
    """Raise ValueError when an answered question would change its type or values, or disappear unconfirmed."""
    old_by_id = {q['id']: q for q in old}
    new_ids = {q['id'] for q in new}
    for i, q in enumerate(new, 1):
        before = old_by_id.get(q['id'])
        if not before or not counts.get(q['id']):
            continue
        try:
            same = _fixed_part(clean([before], 'post', {str(before.get('id')): before})[0]) == _fixed_part(q)
        except ValueError:
            same = before.get('type') == q['type']
        if not same:
            raise ValueError(f'Question {i} already has answers: its type, answer values and slider range cannot '
                             f'change any more (only the wording and the labels). Add a new question instead.')
    gone = [q for q in old if q['id'] not in new_ids and counts.get(q['id'])]
    if gone and not delete_answered:
        raise ValueError(f'"{gone[0]["title"]}" already has answers. Confirm deleting it with its answers.')


# ---------------------------------------------------------------- saving

def save_main(study, questions, delete_answered=False):
    """Store the checked main questions: update by id, create new ones, delete missing ones (with their answers)."""
    old = main_questions(study)
    questions = clean(questions, 'main', {q['id']: q for q in old})
    check_answered(old, questions, answer_counts(study, 'main'), delete_answered)
    types = {t.display: t for t in QuestionType.query.all()}
    existing = {str(q.id): q for q in study.questions}
    for q in questions:
        if q['id'] not in existing and q['id'].isdigit():
            raise ValueError(f'"{q["title"]}" belongs to another study. Reload the page.')
    keep = {q['id'] for q in questions}
    for qid, row in existing.items():
        if qid not in keep:
            Answer.query.filter_by(question_id=row.id).delete(synchronize_session=False)     # many: in bulk
            for o in list(row.options):
                db.session.delete(o)
            db.session.delete(row)
    old_by_id = {q['id']: q for q in old}
    for position, q in enumerate(questions, 1):
        display = TO_DB_TYPE.get(q['type'], q['type'])
        qtype = types.get(display)
        if qtype is None:
            raise ValueError(f'The question type "{display}" is missing in the database (table questiontype).')
        row = existing.get(q['id'])
        if row is None:
            row = Question(study_id=study.id)
            db.session.add(row)
        row.title, row.position, row.questiontype = q['title'], position, qtype
        if row.id is not None and old_by_id.get(q['id']) == q:
            continue                                         # options unchanged
        db.session.flush()
        current = Option.query.filter_by(question_id=row.id).all()
        if q['type'] in CHOICE_TYPES:
            # answer options are matched by their stored value, so answered options keep their row
            wanted = [(o['value'], o['label']) for o in q['options']]
            by_key = {o.value: o for o in current}
        elif q['type'] == 'scale_number':
            # slider settings are rows labelled start/stop/step/start_text/stop_text holding the setting as value
            wanted = [(q[key], db_key) for key, db_key in SLIDER_DB if q[key] != '']      # empty: page default
            by_key = {o.label: o for o in current}
        else:
            wanted, by_key = [], {}
        used = set()
        for pos, (value, label) in enumerate(wanted, 1):
            o = by_key.get(label if q['type'] == 'scale_number' else value)
            if o is None:
                o = Option(question_id=row.id)
                db.session.add(o)
            o.value, o.label, o.position = value, label, pos
            used.add(id(o))
        for o in current:
            if id(o) not in used:
                db.session.delete(o)
    db.session.commit()
    return main_questions(study)


def save_survey(study, kind, questions, delete_answered=False):
    stored = survey_questions(study, kind, strict=True)
    questions = clean(questions, kind, {str(q.get('id')): q for q in stored})
    check_answered(stored, questions, answer_counts(study, kind), delete_answered)
    value = json.dumps(questions, indent=2, ensure_ascii=False) if questions else ''
    if kind == 'pre':
        study.pre_survey_json = value
    else:
        study.post_survey_json = value
    db.session.commit()
    return questions


def save(study, kind, questions, delete_answered=False):
    if kind == 'main':
        return save_main(study, questions, delete_answered)
    return save_survey(study, kind, questions, delete_answered)


# ---------------------------------------------------------------- import

def _from_old_main_export(item):
    """A question of the main-question export before the shared editor (type_display, options with positions)."""
    display = item.get('type_display') or ''
    qtype = FROM_DB_TYPE.get(display, display)
    q = {'title': item.get('title'), 'type': qtype}
    options = sorted(item.get('options') or [], key=lambda o: o.get('position') or 0)
    if qtype == 'scale_number':
        by_label = {o.get('label'): o.get('value') for o in options}
        for key, db_key in SLIDER_DB:
            if by_label.get(db_key) not in (None, ''):
                q[key] = by_label[db_key]
    else:
        q['options'] = [{'value': o.get('value'), 'label': o.get('label')} for o in options]
    return q


def parse_import(data, kind):
    """
    An uploaded question file -> checked questions with new ids, ready to add to a question set.
    Accepts the shared format (also old survey exports) and the old main-question export.
    """
    if isinstance(data, dict) and isinstance(data.get('questions'), list):
        data = data['questions']
    if not isinstance(data, list):
        raise ValueError('The file must contain a list of questions.')
    items = []
    for item in data:
        if not isinstance(item, dict):
            raise ValueError('The file must contain a list of questions.')
        item = _from_old_main_export(item) if 'type_display' in item and 'type' not in item else dict(item)
        item.pop('id', None)
        if kind == 'main':
            item.pop('mandatory', None)
            if item.get('type') == 'heading':
                continue                                    # headings exist only in the surveys
        items.append(item)
    return clean(items, kind)


def export_list(questions):
    """The file content of an export (the shared format; ids are left out, an import gives new ones)."""
    return [{k: v for k, v in q.items() if k != 'id'} for q in questions]
