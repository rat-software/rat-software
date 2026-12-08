"""
Registering classifiers in the database from their folder (command: flask --app app classifier-register).

Every classifier folder (rat-backend/classifier/classifiers/<name>/) has a classifier.json:

    {
      "name": "affiliate_links",                  the folder name; the backend runs classifiers/<name>/<name>.py
      "display_name": "Affiliate Links: ...",     shown in the list of classifiers on the study page
      "description": "...",                       the text under it
      "description_url": null,                    optional link to more information
      "display": true,                            false: registered, but not offered on the study page
      "result_types": ["Organic", "AI Sources"],  the data it works on (names of the table resulttype)
      "register": true,                           false: never registered (e.g. the template folder)
      "dashboard": {...}                          optional: how the analysis dashboard shows its values
    }

The "dashboard" block (result kind, yes/no share, indicators with a view of their own) is described in
app/utils/classifier_dashboard.py; it is checked here and stored in classifier.dashboard.

A classifier needs two things in the database: its row in classifier and one row in classifier_resulttype per
result type, without which the backend never gives it any data. plan() compares a classifier.json with the
database and lists what is missing or different; apply() makes those changes. Result types that are linked in the
database but not listed in the file are reported and only removed with prune=True.
"""
import json
import os

from . import classifier_dashboard as dashboard_config

MANIFEST = 'classifier.json'
FIELDS = ('display_name', 'description', 'description_url', 'display', 'dashboard')


def default_dir():
    """The classifier folders of this checkout (or CLASSIFIERS_DIR, e.g. on a server with another layout)."""
    here = os.path.dirname(os.path.abspath(__file__))
    repo = os.path.abspath(os.path.join(here, '..', '..', '..'))
    return os.environ.get('CLASSIFIERS_DIR') or os.path.join(repo, 'rat-backend', 'classifier', 'classifiers')


class ManifestError(ValueError):
    pass


def read_manifest(folder):
    """The checked contents of <folder>/classifier.json."""
    path = os.path.join(folder, MANIFEST)
    if not os.path.exists(path):
        raise ManifestError(f'{os.path.basename(folder)}: no {MANIFEST}')
    try:
        data = json.load(open(path, encoding='utf-8'))
    except ValueError as e:
        raise ManifestError(f'{path}: not valid JSON ({e})')
    name = os.path.basename(os.path.normpath(folder))
    if data.get('name') != name:
        raise ManifestError(f'{path}: "name" must be the folder name "{name}" (the backend runs classifiers/{name}/{name}.py)')
    if not str(data.get('display_name') or '').strip():
        raise ManifestError(f'{path}: "display_name" is missing')
    types = data.get('result_types')
    # an empty list only for a classifier that chooses its data itself (universal_llm: per LLM task)
    if not isinstance(types, list) or not all(isinstance(t, str) and t.strip() for t in types):
        raise ManifestError(f'{path}: "result_types" must list the result types it works on, e.g. ["Organic", "AI Sources"]')
    if data.get('register', True) and not os.path.exists(os.path.join(folder, f'{name}.py')):
        raise ManifestError(f'{path}: no {name}.py in the folder')
    try:
        dashboard = dashboard_config.validate(data.get('dashboard'))
    except dashboard_config.DashboardConfigError as e:
        raise ManifestError(f'{path}: {e}')
    return {
        'name': name,
        'display_name': str(data['display_name']).strip(),
        'description': str(data.get('description') or '').strip(),
        'description_url': data.get('description_url') or None,
        'display': bool(data.get('display', True)),
        'result_types': [t.strip() for t in types],
        'register': bool(data.get('register', True)),
        'dashboard': dashboard_config.dumps(dashboard),
    }


def folders(base, names=None):
    """Classifier folders under base: the given names, or all folders with a classifier.json."""
    if names:
        return [os.path.join(base, n) for n in names]
    return sorted(os.path.join(base, d) for d in os.listdir(base)
                  if os.path.isdir(os.path.join(base, d)) and os.path.exists(os.path.join(base, d, MANIFEST)))


def without_manifest(base):
    """Folders that look like a classifier (<name>/<name>.py) but have no classifier.json."""
    return sorted(d for d in os.listdir(base) if os.path.isdir(os.path.join(base, d))
                  and os.path.exists(os.path.join(base, d, f'{d}.py'))
                  and not os.path.exists(os.path.join(base, d, MANIFEST)))


def plan(session, manifest, prune=False):
    """The changes that bring the database in line with a manifest: [(kind, text)], kind in create / update /
    link / unlink / extra. Raises ManifestError for result types the database does not know."""
    from ..models import Classifier, ResultType, classifier_resulttype
    known = {rt.name: rt.id for rt in session.query(ResultType).all()}
    unknown = [t for t in manifest['result_types'] if t not in known]
    if unknown:
        raise ManifestError(f'{manifest["name"]}: unknown result type(s) {unknown}; known: {sorted(known)}')
    wanted = {known[t]: t for t in manifest['result_types']}
    changes = []
    clf = session.query(Classifier).filter_by(name=manifest['name']).first()
    if clf is None:
        changes.append(('create', f'add classifier {manifest["name"]} ("{manifest["display_name"]}")'))
        linked = {}
    else:
        for f in FIELDS:
            old, new = getattr(clf, f), manifest[f]
            if f == 'dashboard':
                old = dashboard_config.dumps(dashboard_config.loads(old))   # same block, other spelling: no change
            if (old or None) != (new or None) and not (f == 'display' and bool(old) == bool(new)):
                changes.append(('update', f'{f}: {_short(old)} -> {_short(new)}'))
        rows = session.execute(classifier_resulttype.select().where(classifier_resulttype.c.classifier == clf.id)).fetchall()
        ids = {r.resulttype for r in rows}
        names = {v: k for k, v in known.items()}
        linked = {i: names.get(i, str(i)) for i in ids}
    for rt_id, rt_name in wanted.items():
        if rt_id not in linked:
            changes.append(('link', f'works on {rt_name}'))
    if not wanted:
        changes.append(('extra', 'no result types: the backend gives it no data unless it chooses its data itself '
                                 '(like universal_llm)'))
    for rt_id, rt_name in linked.items():
        if rt_id not in wanted:
            changes.append(('unlink' if prune else 'extra',
                            f'no longer on {rt_name}' if prune else f'also linked to {rt_name} (not in {MANIFEST}; --prune removes it)'))
    return changes


def apply(session, manifest, prune=False):
    """Makes the changes of plan(); returns them. The caller commits."""
    from ..models import Classifier, ResultType, classifier_resulttype
    changes = plan(session, manifest, prune)
    if not any(k in ('create', 'update', 'link', 'unlink') for k, _ in changes):
        return changes
    clf = session.query(Classifier).filter_by(name=manifest['name']).first()
    if clf is None:
        _move_sequence_past_max(session)
        clf = Classifier(name=manifest['name'])
        session.add(clf)
    for f in FIELDS:
        setattr(clf, f, manifest[f])
    session.flush()
    known = {rt.name: rt.id for rt in session.query(ResultType).all()}
    wanted = {known[t] for t in manifest['result_types']}
    have = {r.resulttype for r in session.execute(
        classifier_resulttype.select().where(classifier_resulttype.c.classifier == clf.id)).fetchall()}
    for rt_id in wanted - have:
        session.execute(classifier_resulttype.insert().values(classifier=clf.id, resulttype=rt_id))
    if prune:
        for rt_id in have - wanted:
            session.execute(classifier_resulttype.delete().where(
                (classifier_resulttype.c.classifier == clf.id) & (classifier_resulttype.c.resulttype == rt_id)))
    return changes


def manifest_from_db(session, name):
    """A classifier.json for a classifier that is already in the database (to describe existing ones)."""
    from ..models import Classifier, ResultType, classifier_resulttype
    clf = session.query(Classifier).filter_by(name=name).first()
    if clf is None:
        raise ManifestError(f'no classifier {name} in the database')
    names = {rt.id: rt.name for rt in session.query(ResultType).all()}
    rows = session.execute(classifier_resulttype.select().where(classifier_resulttype.c.classifier == clf.id)).fetchall()
    return {'name': clf.name, 'display_name': clf.display_name, 'description': clf.description or '',
            'description_url': clf.description_url, 'display': bool(clf.display),
            'result_types': [names[r.resulttype] for r in sorted(rows, key=lambda r: r.resulttype)],
            **({'dashboard': json.loads(clf.dashboard)} if dashboard_config.loads(clf.dashboard) else {})}


def _move_sequence_past_max(session):
    """The ids of earlier classifiers were partly written by hand: the next id must be past the highest one."""
    from sqlalchemy import text
    if session.get_bind().dialect.name == 'postgresql':
        session.execute(text("SELECT setval(pg_get_serial_sequence('classifier', 'id'), "
                             "GREATEST((SELECT COALESCE(max(id), 0) FROM classifier), 1))"))


def _short(value):
    text = repr(value)
    return text if len(text) <= 70 else text[:67] + '...'
