"""
How the analysis dashboard shows a classifier: the optional "dashboard" block of its classifier.json.
Guide for people adding classifiers: rat-backend/classifier/CLASSIFIER_GUIDE.md, section 4.

The block says what the values mean, so the dashboard does not have to guess from the number of distinct values:

    "dashboard": {
      "result": {                                  the value in classifier_result
        "kind": "count",                           score | count | number | boolean | categories
        "label": "Affiliate links per page",       optional heading of the table
        "yes_no": {"yes": "with affiliate links",  count / boolean: share of pages with at least one / true
                   "no": "without affiliate links"},
        "groups": [[0, 0], [1, 1], [2, 5], [21, null]]   count / number: ranges (null: no upper end)
      },
      "indicators": [                              indicators (classifier_indicator) worth a view of their own
        {"key": "affiliate_links_per_network",     the name the classifier stores the indicator under
         "kind": "counter",                        counter | number | boolean | categories
         "label": "Affiliate networks",
         "strip_prefix": "aff_link_",              counter: removed from the names (aff_link_amazon -> amazon)
         "top": 10}                                counter / categories: rows shown (default 10)
      ],
      "top_domains": {                             a top domains card of the results whose value matches
        "where": {"min": 1},                       min / max (numbers, inclusive) and / or equals (a list of values)
        "label": "Top domains with affiliate links"
      }
    }

Kinds:
    score       a value on a fixed scale (min / max, default 0-100); groups of equal width ("bins", default 5),
                the same in table and chart; with few values the values themselves are listed as well
    count       a number of things on a page (0, 1, 2, ...); yes/no share and ranges ("groups")
    number      any other number; ranges ("groups", required)
    boolean     true / false (also 1 / 0, yes / no)
    categories  fixed levels or text; "values" gives the order (levels that never occur are shown with 0),
                "labels" readable names ({"PRO": "In favour"})
    counter     (indicators only) a JSON object of names and counts per page, e.g. {"amazon": 3, "awin": 1}:
                pages with each name and the total count

Without a block the dashboard infers the kind from the values (guess_kind). Status values ("in process", errors,
excluded results) are never categories: they are counted apart (status line), and shares are shares of the
classified items. validate() checks a block (classifier-register, migration); summarize() and summarize_counter()
turn the counted values into what the template shows.
"""
import json
import math

KINDS = ('score', 'count', 'number', 'boolean', 'categories')
INDICATOR_KINDS = ('counter', 'number', 'boolean', 'categories')

DEFAULT_COUNT_GROUPS = [[0, 0], [1, 1], [2, 5], [6, 20], [21, None]]
MAX_ROWS = 15            # categories without a fixed list: the most frequent, then "Other values"
FEW_VALUES = 10          # score: up to this many classified items, the values themselves are listed
TEXT_LENGTH = 40         # guessed kind: values longer than this on average are free text (e.g. an LLM's reasoning)

IN_PROCESS = {'in process'}
EXCLUDED = {'excluded'}
ERRORS = {'error', 'source_failed', 'classifier_error', 'classifier_failed_permanently', 'error_local_backend'}
TRUE_VALUES = {'true', '1', 'yes', 'ja'}
FALSE_VALUES = {'false', '0', 'no', 'nein'}


class DashboardConfigError(ValueError):
    pass


# --------------------------------------------------------------------------------------------------------------
# configuration
# --------------------------------------------------------------------------------------------------------------

def validate(block, where='dashboard'):
    """A checked and completed copy of a "dashboard" block; DashboardConfigError names the first problem."""
    if block is None:
        return None
    if not isinstance(block, dict):
        raise DashboardConfigError(f'{where} must be an object')
    unknown = set(block) - {'result', 'indicators', 'top_domains'}
    if unknown:
        raise DashboardConfigError(f'{where}: unknown field(s) {sorted(unknown)}; allowed: result, indicators, '
                                   f'top_domains')
    out = {}
    if 'result' in block:
        out['result'] = _validate_view(block['result'], f'{where}.result', KINDS)
    indicators = block.get('indicators', [])
    if not isinstance(indicators, list):
        raise DashboardConfigError(f'{where}.indicators must be a list')
    seen = set()
    checked = []
    for i, ind in enumerate(indicators):
        path = f'{where}.indicators[{i}]'
        if not isinstance(ind, dict) or not str(ind.get('key') or '').strip():
            raise DashboardConfigError(f'{path}: "key" (the name of the indicator) is missing')
        key = str(ind['key']).strip()
        if key in seen:
            raise DashboardConfigError(f'{path}: indicator "{key}" is listed twice')
        seen.add(key)
        view = _validate_view(ind, path, INDICATOR_KINDS, extra=('key',))
        view['key'] = key
        checked.append(view)
    if checked:
        out['indicators'] = checked
    if 'top_domains' in block:
        out['top_domains'] = _validate_top_domains(block['top_domains'], f'{where}.top_domains')
    return out


def _validate_top_domains(view, path):
    if not isinstance(view, dict):
        raise DashboardConfigError(f'{path} must be an object')
    unknown = set(view) - {'where', 'label'}
    if unknown:
        raise DashboardConfigError(f'{path}: unknown field(s) {sorted(unknown)}')
    if not str(view.get('label') or '').strip():
        raise DashboardConfigError(f'{path}: "label" (the title of the card) is missing')
    cond = view.get('where')
    if not isinstance(cond, dict) or not cond:
        raise DashboardConfigError(f'{path}.where needs min, max and / or equals')
    unknown = set(cond) - {'min', 'max', 'equals'}
    if unknown:
        raise DashboardConfigError(f'{path}.where: unknown field(s) {sorted(unknown)}')
    out = {}
    for k in ('min', 'max'):
        if k in cond:
            if not isinstance(cond[k], (int, float)) or isinstance(cond[k], bool):
                raise DashboardConfigError(f'{path}.where.{k} must be a number')
            out[k] = cond[k]
    if 'min' in out and 'max' in out and out['min'] > out['max']:
        raise DashboardConfigError(f'{path}.where: min is larger than max')
    if 'equals' in cond:
        values = cond['equals'] if isinstance(cond['equals'], list) else [cond['equals']]
        if not values:
            raise DashboardConfigError(f'{path}.where.equals must name at least one value')
        out['equals'] = [str(v) for v in values]
    return {'where': out, 'label': str(view['label']).strip()}


def matches(value, where):
    """Whether a stored value meets a top_domains condition (status values never do)."""
    if status_of(value):
        return False
    v = str(value).strip()
    if 'equals' in where and v not in where['equals']:
        return False
    if 'min' in where or 'max' in where:
        x = _number(v)
        if x is None or ('min' in where and x < where['min']) or ('max' in where and x > where['max']):
            return False
    return True


def _validate_view(view, path, kinds, extra=()):
    if not isinstance(view, dict):
        raise DashboardConfigError(f'{path} must be an object')
    kind = view.get('kind')
    if kind not in kinds:
        raise DashboardConfigError(f'{path}.kind must be one of {", ".join(kinds)}')
    allowed = {'kind', 'label', 'min', 'max', 'bins', 'groups', 'yes_no', 'values', 'labels', 'strip_prefix', 'top',
               *extra}
    unknown = set(view) - allowed
    if unknown:
        raise DashboardConfigError(f'{path}: unknown field(s) {sorted(unknown)}')
    out = {'kind': kind}
    if view.get('label') is not None:
        out['label'] = str(view['label']).strip()
    if kind == 'score':
        lo, hi = view.get('min', 0), view.get('max', 100)
        bins = view.get('bins', 5)
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (lo, hi)) or lo >= hi:
            raise DashboardConfigError(f'{path}: "min" and "max" must be numbers with min < max')
        if not isinstance(bins, int) or isinstance(bins, bool) or not 1 <= bins <= 50:
            raise DashboardConfigError(f'{path}: "bins" must be a whole number from 1 to 50')
        out.update(min=lo, max=hi, bins=bins)
    if kind in ('count', 'number'):
        groups = view.get('groups', DEFAULT_COUNT_GROUPS if kind == 'count' else None)
        if groups is None:
            raise DashboardConfigError(f'{path}: "groups" (ranges like [[0, 10], [11, null]]) is required for number')
        out['groups'] = _validate_groups(groups, path)
    if kind in ('count', 'boolean'):
        yes_no = view.get('yes_no')
        if yes_no is not None:
            if not isinstance(yes_no, dict) or not all(str(yes_no.get(k) or '').strip() for k in ('yes', 'no')):
                raise DashboardConfigError(f'{path}.yes_no needs the texts "yes" and "no"')
            out['yes_no'] = {'yes': str(yes_no['yes']).strip(), 'no': str(yes_no['no']).strip()}
    if 'values' in view:
        values = view['values']
        if kind != 'categories' or not isinstance(values, list) or not values:
            raise DashboardConfigError(f'{path}: "values" (a list of levels) is only for kind categories')
        out['values'] = [str(v) for v in values]
    if 'labels' in view:
        if not isinstance(view['labels'], dict):
            raise DashboardConfigError(f'{path}.labels must map values to names')
        out['labels'] = {str(k): str(v) for k, v in view['labels'].items()}
    if 'strip_prefix' in view:
        if kind != 'counter':
            raise DashboardConfigError(f'{path}: "strip_prefix" is only for kind counter')
        out['strip_prefix'] = str(view['strip_prefix'])
    if 'top' in view:
        if not isinstance(view['top'], int) or isinstance(view['top'], bool) or view['top'] < 1:
            raise DashboardConfigError(f'{path}: "top" must be a whole number of at least 1')
        out['top'] = view['top']
    return out


def _validate_groups(groups, path):
    if not isinstance(groups, list) or not groups:
        raise DashboardConfigError(f'{path}.groups must be a list of ranges like [[0, 0], [1, 5], [6, null]]')
    out = []
    previous_hi = None
    for g in groups:
        if (not isinstance(g, list) or len(g) != 2 or not isinstance(g[0], (int, float)) or isinstance(g[0], bool)
                or not (g[1] is None or (isinstance(g[1], (int, float)) and not isinstance(g[1], bool)))):
            raise DashboardConfigError(f'{path}.groups: {g!r} is not a range [from, to] (to may be null)')
        if g[1] is not None and g[1] < g[0]:
            raise DashboardConfigError(f'{path}.groups: {g!r} ends before it starts')
        if previous_hi is None and out:
            raise DashboardConfigError(f'{path}.groups: a range after an open one ({out[-1]!r}) is never reached')
        if previous_hi is not None and g[0] <= previous_hi:
            raise DashboardConfigError(f'{path}.groups: {g!r} overlaps the range before it')
        out.append([g[0], g[1]])
        previous_hi = g[1]
    return out


def dumps(block):
    """The stored form (column classifier.dashboard): stable, so a registration can tell whether it changed."""
    return json.dumps(block, sort_keys=True, ensure_ascii=False) if block else None


def loads(text):
    """The stored block, or None (also for a column that is empty or no longer valid)."""
    if not text:
        return None
    try:
        return validate(json.loads(text))
    except (ValueError, TypeError):
        return None


# --------------------------------------------------------------------------------------------------------------
# summaries
# --------------------------------------------------------------------------------------------------------------

def status_of(value):
    """'in_process', 'failed', 'excluded' or None for a real value."""
    v = str(value).strip().lower()
    if v in IN_PROCESS:
        return 'in_process'
    if v in EXCLUDED:
        return 'excluded'
    if v in ERRORS or v.startswith('error'):
        return 'failed'
    return None


def _number(value):
    try:
        n = float(str(value).split(':')[-1].strip())
    except (ValueError, TypeError):
        return None
    return n if n == n and n not in (float('inf'), float('-inf')) else None


def _fmt(n):
    return str(int(n)) if float(n).is_integer() else f'{n:g}'


def guess_kind(values):
    """Kind for a classifier without a "dashboard" block, from its classified values (dict value -> count)."""
    numbers = [_number(v) for v in values]
    if not values or any(n is None for n in numbers):
        # free text, not categories: long answers (sentences), or mostly different answers
        long_text = sum(len(str(v)) for v in values) / len(values) > TEXT_LENGTH if values else False
        if long_text or (len(values) > 10 and len(values) * 2 > sum(values.values())):
            return {'kind': 'text'}
        return {'kind': 'categories'}
    if all(float(n).is_integer() for n in numbers) and max(numbers) <= 10 and len(values) <= 10:
        return {'kind': 'categories', 'numeric_order': True}   # a few fixed levels (e.g. 1-5)
    if min(numbers) >= 0 and max(numbers) <= 100:
        return {'kind': 'score', 'min': 0, 'max': 100, 'bins': 5}
    return {'kind': 'categories', 'numeric_order': True}


def summarize(stats, config=None):
    """
    What the dashboard shows for one classifier value (or JSON key) of one source type.

    stats: {value: number of items}. config: the "result" view of the dashboard block, or None (guessed).
    Returns {kind, label, status, total, rows: [{label, count, percentage}], chart, yes_no, values, examples}.
    """
    status = {'in_process': 0, 'failed': 0, 'excluded': 0}
    classified = {}
    for value, count in (stats or {}).items():
        s = status_of(value)
        if s:
            status[s] += count
        else:
            key = str(value).strip()
            classified[key] = classified.get(key, 0) + count
    total = sum(classified.values())
    view = dict(config) if config else guess_kind(classified)
    out = {'kind': view['kind'], 'label': view.get('label'), 'status': status, 'total': total, 'rows': [],
           'chart': None, 'yes_no': None, 'values': None, 'examples': None, 'guessed': config is None}

    def share(n):
        return (n / total * 100) if total else 0

    kind = view['kind']
    if kind == 'text':
        out['distinct'] = len(classified)
        out['examples'] = [v for v, _ in sorted(classified.items(), key=lambda kv: -kv[1])[:3]]
        return out

    if kind == 'score':
        lo, hi, bins = view['min'], view['max'], view['bins']
        width = (hi - lo) / bins
        counts = [0] * bins
        outside = {}
        for value, n in classified.items():
            x = _number(value)
            if x is None or x < lo or x > hi:
                outside[value] = outside.get(value, 0) + n
                continue
            # first group [min, min + width], every other one (a, b]: 20 belongs to 0-20, 20.5 to >20-40
            i = 0 if x == lo else math.ceil((x - lo) / width) - 1
            counts[min(bins - 1, max(0, i))] += n
        labels = []
        for i in range(bins):
            a, b = lo + i * width, lo + (i + 1) * width
            labels.append(f'{_fmt(a)}–{_fmt(b)}' if i == 0 else f'>{_fmt(a)}–{_fmt(b)}')
        out['rows'] = [{'label': lab, 'count': n, 'percentage': share(n)} for lab, n in zip(labels, counts)]
        out['rows'] += [{'label': f'{v} (outside {_fmt(lo)}–{_fmt(hi)})', 'count': n, 'percentage': share(n)}
                        for v, n in outside.items()]
        out['chart'] = {'type': 'bar', 'labels': labels, 'counts': counts} if total else None
        if 0 < total <= FEW_VALUES:
            values = []
            for value, n in classified.items():
                x = _number(value)
                if x is not None:
                    values += [x] * n
            out['values'] = [_fmt(round(x, 2)) for x in sorted(values)]
        return out

    if kind in ('count', 'number'):
        groups = view['groups']
        counts = [0] * len(groups)
        other = {}
        for value, n in classified.items():
            x = _number(value)
            for i, (a, b) in enumerate(groups):
                if x is not None and x >= a and (b is None or x <= b):
                    counts[i] += n
                    break
            else:
                other[value] = other.get(value, 0) + n
        labels = [(_fmt(a) if a == b else f'{_fmt(a)}–{_fmt(b)}') if b is not None else f'{_fmt(a)} or more'
                  for a, b in groups]
        out['rows'] = [{'label': lab, 'count': n, 'percentage': share(n)} for lab, n in zip(labels, counts)]
        out['rows'] += [{'label': str(v), 'count': n, 'percentage': share(n)} for v, n in other.items()]
        if kind == 'count':
            yes = sum(n for value, n in classified.items() if (_number(value) or 0) > 0)
            texts = view.get('yes_no') or {'yes': 'at least one', 'no': 'none'}
            out['yes_no'] = {'yes': yes, 'no': total - yes, 'yes_text': texts['yes'], 'no_text': texts['no'],
                             'yes_share': share(yes)}
        if sum(1 for n in counts if n) >= 2:
            out['chart'] = {'type': 'bar', 'labels': labels, 'counts': counts}
        return out

    if kind == 'boolean':
        yes = sum(n for v, n in classified.items() if v.lower() in TRUE_VALUES)
        no = sum(n for v, n in classified.items() if v.lower() in FALSE_VALUES)
        texts = view.get('yes_no') or {'yes': 'Yes', 'no': 'No'}
        out['yes_no'] = {'yes': yes, 'no': no, 'yes_text': texts['yes'], 'no_text': texts['no'], 'yes_share': share(yes)}
        out['rows'] = [{'label': texts['yes'], 'count': yes, 'percentage': share(yes)},
                       {'label': texts['no'], 'count': no, 'percentage': share(no)}]
        out['rows'] += [{'label': v, 'count': n, 'percentage': share(n)} for v, n in classified.items()
                        if v.lower() not in TRUE_VALUES | FALSE_VALUES]
        if yes and no:
            out['chart'] = {'type': 'bar', 'labels': [texts['yes'], texts['no']], 'counts': [yes, no]}
        return out

    # categories
    labels = view.get('labels') or {}
    if view.get('values'):
        order = list(view['values'])
        rows = [(v, classified.get(v, 0)) for v in order]
        rows += sorted(((v, n) for v, n in classified.items() if v not in order), key=lambda kv: -kv[1])
        fixed = True
    else:
        fixed = False
        if view.get('numeric_order'):
            rows = sorted(classified.items(), key=lambda kv: _number(kv[0]))
        else:
            rows = sorted(classified.items(), key=lambda kv: -kv[1])
        if len(rows) > MAX_ROWS:
            rest = sum(n for _, n in rows[MAX_ROWS:])
            rows = rows[:MAX_ROWS] + [('… (other values)', rest)]
    out['rows'] = [{'label': labels.get(v, v), 'count': n, 'percentage': share(n)} for v, n in rows]
    if total and (len([n for _, n in rows if n]) >= 2 or (fixed and len(rows) >= 2)):
        out['chart'] = {'type': 'bar', 'labels': [r['label'] for r in out['rows']],
                        'counts': [r['count'] for r in out['rows']]}
    return out


def summarize_counter(values, config):
    """
    An indicator of kind counter: values is {stored JSON text: number of items}, each text an object of
    names and counts for one item ({"aff_link_amazon": 3}). Rows: per name the items that have it, their share of
    all items with the indicator, and the total count; the most frequent first ("top" rows, then the rest).
    """
    prefix = config.get('strip_prefix') or ''
    items = 0
    pages = {}
    totals = {}
    status = {'in_process': 0, 'failed': 0, 'excluded': 0}
    for text, n in (values or {}).items():
        s = status_of(text)
        if s:
            status[s] += n
            continue
        try:
            data = json.loads(text) if isinstance(text, str) else text
        except ValueError:
            continue
        if not isinstance(data, dict):
            continue
        items += n
        for name, count in data.items():
            c = _number(count) or 0
            if c <= 0:
                continue
            name = str(name)
            name = name[len(prefix):] if prefix and name.startswith(prefix) else name
            pages[name] = pages.get(name, 0) + n
            totals[name] = totals.get(name, 0) + c * n
    ranked = sorted(pages, key=lambda k: (-pages[k], -totals[k], k))
    top = config.get('top', 10)
    rows = [{'label': k, 'count': pages[k], 'total': _fmt(totals[k]),
             'percentage': (pages[k] / items * 100) if items else 0} for k in ranked[:top]]
    rest = ranked[top:]
    if rest:
        rows.append({'label': f'{len(rest)} other(s)', 'count': sum(pages[k] for k in rest),
                     'total': _fmt(sum(totals[k] for k in rest)), 'percentage': None})
    with_any = sum(n for text, n in (values or {}).items() if not status_of(text) and _has_positive(text))
    return {'kind': 'counter', 'label': config.get('label') or config['key'], 'total': items, 'with_any': with_any,
            'status': status, 'rows': rows,
            'chart': ({'type': 'hbar', 'labels': [r['label'] for r in rows[:top]],
                       'counts': [r['count'] for r in rows[:top]]} if rows else None)}


def _has_positive(text):
    try:
        data = json.loads(text) if isinstance(text, str) else text
    except ValueError:
        return False
    return isinstance(data, dict) and any((_number(c) or 0) > 0 for c in data.values())
