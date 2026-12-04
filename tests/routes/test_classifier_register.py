"""
flask classifier-register (app/utils/classifier_registry.py): a classifier gets its row in classifier and its result
types in classifier_resulttype from <folder>/classifier.json; running it again changes nothing that is right.
"""
import json

import pytest

from app import db
from app.models import Classifier, ResultType, classifier_resulttype

TYPES = ['Organic', 'AI', 'Snippets of Organic Results', 'Chatbot', 'SERP', 'AI Sources', 'image']


@pytest.fixture
def result_types(app):
    with app.app_context():
        for i, name in enumerate(TYPES, 1):
            if db.session.get(ResultType, i) is None:
                db.session.add(ResultType(id=i, name=name, display=name))
        db.session.commit()


def make_folder(tmp_path, name, **manifest):
    folder = tmp_path / name
    folder.mkdir()
    (folder / f'{name}.py').write_text('# classifier\n')
    data = {'name': name, 'display_name': f'{name} display', 'description': 'what it does',
            'description_url': None, 'display': True, 'result_types': ['Organic', 'AI Sources']}
    data.update(manifest)
    (folder / 'classifier.json').write_text(json.dumps(data))
    return folder


def run(app, *args):
    return app.test_cli_runner().invoke(args=['classifier-register', *args])


def linked(app, name):
    with app.app_context():
        clf = Classifier.query.filter_by(name=name).one()
        rows = db.session.execute(classifier_resulttype.select().where(classifier_resulttype.c.classifier == clf.id)).fetchall()
        names = {rt.id: rt.name for rt in ResultType.query.all()}
        return clf, sorted(names[r.resulttype] for r in rows)


def cleanup(app, *names):
    with app.app_context():
        for clf in Classifier.query.filter(Classifier.name.in_(names)).all():
            db.session.execute(classifier_resulttype.delete().where(classifier_resulttype.c.classifier == clf.id))
            db.session.delete(clf)
        db.session.commit()


def test_a_new_classifier_with_its_result_types(app, tmp_path, result_types):
    make_folder(tmp_path, 'my_analyzer')
    r = run(app, 'my_analyzer', '--dir', str(tmp_path))
    assert r.exit_code == 0, r.output
    assert 'add classifier my_analyzer' in r.output and 'works on Organic' in r.output
    clf, types = linked(app, 'my_analyzer')
    assert clf.display_name == 'my_analyzer display' and clf.display is True
    assert types == ['AI Sources', 'Organic']
    again = run(app, 'my_analyzer', '--dir', str(tmp_path))
    assert 'my_analyzer: up to date' in again.output
    cleanup(app, 'my_analyzer')


def test_dry_run_changes_nothing(app, tmp_path, result_types):
    make_folder(tmp_path, 'dry_one')
    r = run(app, 'dry_one', '--dir', str(tmp_path), '--dry-run')
    assert 'would add classifier dry_one' in r.output and 'Dry run: nothing changed.' in r.output
    with app.app_context():
        assert Classifier.query.filter_by(name='dry_one').first() is None


def test_texts_and_result_types_follow_the_file(app, tmp_path, result_types):
    folder = make_folder(tmp_path, 'changing')
    run(app, 'changing', '--dir', str(tmp_path))
    data = json.loads((folder / 'classifier.json').read_text())
    data.update(display_name='New name', display=False, result_types=['Organic'])
    (folder / 'classifier.json').write_text(json.dumps(data))
    r = run(app, 'changing', '--dir', str(tmp_path))
    assert 'display_name' in r.output and 'note: also linked to AI Sources' in r.output
    clf, types = linked(app, 'changing')
    assert clf.display_name == 'New name' and clf.display is False and types == ['AI Sources', 'Organic']
    run(app, 'changing', '--dir', str(tmp_path), '--prune')
    assert linked(app, 'changing')[1] == ['Organic']                 # removed only with --prune
    cleanup(app, 'changing')


def test_mistakes_are_named(app, tmp_path, result_types):
    make_folder(tmp_path, 'typo', result_types=['Organic', 'AI Source'])
    r = run(app, 'typo', '--dir', str(tmp_path))
    assert r.exit_code == 1 and "unknown result type(s) ['AI Source']" in r.output and 'AI Sources' in r.output
    with app.app_context():
        assert Classifier.query.filter_by(name='typo').first() is None
    wrong = make_folder(tmp_path, 'wrong_name')
    (wrong / 'classifier.json').write_text(json.dumps({'name': 'other', 'display_name': 'x', 'result_types': ['Organic']}))
    assert 'must be the folder name' in run(app, 'wrong_name', '--dir', str(tmp_path)).output
    (tmp_path / 'no_json').mkdir()
    (tmp_path / 'no_json' / 'no_json.py').write_text('#')
    assert 'no classifier.json' in run(app, 'no_json', '--dir', str(tmp_path)).output


def test_all_skips_the_template_and_lists_folders_without_a_file(app, tmp_path, result_types):
    make_folder(tmp_path, 'template_like', register=False)
    make_folder(tmp_path, 'real_one')
    (tmp_path / 'plain').mkdir()
    (tmp_path / 'plain' / 'plain.py').write_text('#')
    r = run(app, '--all', '--dir', str(tmp_path))
    assert 'template_like: skipped ("register": false)' in r.output
    assert 'real_one: add classifier' in r.output and 'plain: no classifier.json' in r.output
    with app.app_context():
        assert Classifier.query.filter_by(name='template_like').first() is None
    cleanup(app, 'real_one')


def test_write_json_from_the_database(app, tmp_path, result_types):
    make_folder(tmp_path, 'described')
    run(app, 'described', '--dir', str(tmp_path))
    (tmp_path / 'described' / 'classifier.json').unlink()
    r = run(app, '--write-json', 'described', '--dir', str(tmp_path))
    assert 'wrote' in r.output
    data = json.loads((tmp_path / 'described' / 'classifier.json').read_text())
    assert data['name'] == 'described' and sorted(data['result_types']) == ['AI Sources', 'Organic']
    cleanup(app, 'described')


def test_the_repository_folders_are_described():
    """Every classifier folder of this repository has a valid classifier.json (the template is not registered)."""
    from app.utils import classifier_registry as reg
    base = reg.default_dir()
    assert reg.without_manifest(base) == []
    manifests = {m['name']: m for m in (reg.read_manifest(f) for f in reg.folders(base))}
    assert manifests['classifier_template']['register'] is False
    for name in ('seo_score', 'readability_score', 'geo_score'):
        assert manifests[name]['result_types'], name
