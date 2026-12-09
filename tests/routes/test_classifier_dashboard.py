"""
How the analysis dashboard shows a classifier (app/utils/classifier_dashboard.py): the "dashboard" block of
classifier.json says what the value is (score, count, ...) and which indicators get a view of their own; without it
the kind is guessed. Status values (in process, errors, excluded) are counted apart, never as values.
"""
import importlib.util
import json
import os
from datetime import datetime

import pytest

from app import db
from app.models import Classifier, ClassifierIndicator, ClassifierResult, Result, Study, User
from app.utils import classifier_dashboard as cd
from app.views.analysis_func import get_classifier_top_domains
from app.utils import classifier_registry as reg

from .test_assignment import make_study  # noqa: F401  (fixture)
from .test_classifier_register import make_folder, result_types, run, cleanup  # noqa: F401  (fixtures)

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
SCORE = cd.validate({'result': {'kind': 'score'}})['result']
COUNT = cd.validate({'result': {'kind': 'count', 'yes_no': {'yes': 'with links', 'no': 'without links'}}})['result']


def rows(summary):
    return [(r['label'], r['count']) for r in summary['rows']]


# ---- the block --------------------------------------------------------------------------------------------------

def test_defaults_are_filled_in():
    assert SCORE == {'kind': 'score', 'min': 0, 'max': 100, 'bins': 5}
    assert COUNT['groups'] == cd.DEFAULT_COUNT_GROUPS
    assert cd.validate(None) is None


@pytest.mark.parametrize('block, message', [
    ({'result': {'kind': 'histogram'}}, 'kind must be one of score, count'),
    ({'result': {'kind': 'score', 'colour': 'red'}}, "unknown field(s) ['colour']"),
    ({'charts': {}}, "unknown field(s) ['charts']"),
    ({'result': {'kind': 'score', 'min': 100, 'max': 0}}, 'min < max'),
    ({'result': {'kind': 'number'}}, '"groups"'),
    ({'result': {'kind': 'count', 'groups': [[0, 5], [3, 10]]}}, 'overlaps'),
    ({'result': {'kind': 'count', 'groups': [[0, None], [3, 10]]}}, 'never reached'),
    ({'result': {'kind': 'count', 'yes_no': {'yes': 'with'}}}, '"yes" and "no"'),
    ({'result': {'kind': 'score', 'values': ['a']}}, 'only for kind categories'),
    ({'indicators': [{'kind': 'counter'}]}, '"key"'),
    ({'indicators': [{'key': 'a', 'kind': 'score'}]}, 'kind must be one of counter'),
    ({'indicators': [{'key': 'a', 'kind': 'counter'}, {'key': 'a', 'kind': 'counter'}]}, 'listed twice'),
    ({'top_domains': {'where': {'min': 1}}}, '"label"'),
    ({'top_domains': {'label': 'x', 'where': {}}}, 'needs min, max and / or equals'),
    ({'top_domains': {'label': 'x', 'where': {'above': 1}}}, "unknown field(s) ['above']"),
    ({'top_domains': {'label': 'x', 'where': {'min': 5, 'max': 1}}}, 'min is larger than max'),
])
def test_mistakes_in_the_block_are_named(block, message):
    with pytest.raises(cd.DashboardConfigError) as e:
        cd.validate(block)
    assert message in str(e.value)


def test_top_domains_condition():
    where = cd.validate({'top_domains': {'label': 'x', 'where': {'min': 1}}})['top_domains']['where']
    assert [cd.matches(v, where) for v in ('0', '1', '12', 'in process', 'error', 'n/a')] ==         [False, True, True, False, False, False]
    assert cd.matches('PRO', {'equals': ['PRO', 'CONTRA']}) and not cd.matches('NEUTRAL', {'equals': ['PRO']})
    assert cd.matches('55', {'min': 50, 'max': 60}) and not cd.matches('61', {'min': 50, 'max': 60})


# ---- summaries --------------------------------------------------------------------------------------------------

def test_score_groups_are_the_same_in_table_and_chart():
    s = cd.summarize({'0': 1, '20': 1, '20.5': 1, '61': 1, '100': 1}, SCORE)
    assert rows(s) == [('0–20', 2), ('>20–40', 1), ('>40–60', 0), ('>60–80', 1), ('>80–100', 1)]
    assert s['chart']['labels'] == [label for label, _ in rows(s)] and s['chart']['counts'] == [2, 1, 0, 1, 1]


def test_few_scores_also_list_the_values():
    s = cd.summarize({'35.65': 1, '38.08': 1, '69.79': 1}, SCORE)
    assert s['values'] == ['35.65', '38.08', '69.79']
    many = cd.summarize({str(i): 1 for i in range(11)}, SCORE)
    assert many['values'] is None


def test_status_values_are_counted_apart_and_shares_are_of_the_classified():
    s = cd.summarize({'50': 2, '70': 2, 'in process': 5, 'error_api': 1, 'source_failed': 1, 'excluded': 3}, SCORE)
    assert s['status'] == {'in_process': 5, 'failed': 2, 'excluded': 3}
    assert s['total'] == 4 and [r['percentage'] for r in s['rows'] if r['count']] == [50.0, 50.0]


def test_count_has_a_yes_no_share_and_no_chart_when_all_are_zero():
    s = cd.summarize({'0': 22}, COUNT)
    assert s['yes_no'] == {'yes': 0, 'no': 22, 'yes_text': 'with links', 'no_text': 'without links', 'yes_share': 0.0}
    assert s['chart'] is None
    mixed = cd.summarize({'0': 10, '3': 4, '40': 1}, COUNT)
    assert mixed['yes_no']['yes'] == 5
    assert rows(mixed) == [('0', 10), ('1', 0), ('2–5', 4), ('6–20', 0), ('21 or more', 1)]
    assert mixed['chart']['counts'] == [10, 0, 4, 0, 1]


def test_fixed_categories_keep_their_order_and_show_levels_that_never_occur():
    view = cd.validate({'result': {'kind': 'categories', 'values': ['PRO', 'CONTRA', 'NEUTRAL'],
                                   'labels': {'PRO': 'In favour'}}})['result']
    s = cd.summarize({'NEUTRAL': 12, 'PRO': 5, 'in process': 5}, view)
    assert rows(s) == [('In favour', 5), ('CONTRA', 0), ('NEUTRAL', 12)]


def test_boolean():
    s = cd.summarize({'true': 3, 'false': 1}, cd.validate({'result': {'kind': 'boolean'}})['result'])
    assert s['yes_no']['yes'] == 3 and rows(s) == [('Yes', 3), ('No', 1)]


def test_guessed_kinds():
    """LLM tasks and classifiers without a block: free text is not made into categories."""
    assert cd.summarize({'NEUTRAL': 12, 'PRO': 5})['kind'] == 'categories'
    reasons = {f'The text explains the topic in a neutral way, number {i}.': 1 for i in range(6)}
    text = cd.summarize(reasons)
    assert text['kind'] == 'text' and text['distinct'] == 6 and len(text['examples']) == 3 and text['chart'] is None
    assert cd.summarize({'35.65': 1, '51.8': 1})['kind'] == 'score'
    assert cd.summarize({'1': 4, '2': 1, '5': 2})['kind'] == 'categories'          # a few fixed levels (1-5)


def test_counter_of_names():
    view = cd.validate({'indicators': [{'key': 'per_network', 'kind': 'counter', 'strip_prefix': 'aff_link_',
                                        'top': 1}]})['indicators'][0]
    s = cd.summarize_counter({'{"aff_link_amazon": 3, "aff_link_awin": 1}': 2, '{}': 5,
                              '{"aff_link_amazon": 1}': 1, 'in process': 2}, view)
    assert s['total'] == 8 and s['with_any'] == 3 and s['status']['in_process'] == 2
    assert s['rows'][0] == {'label': 'amazon', 'count': 3, 'total': '7', 'percentage': 37.5}
    assert s['rows'][1]['label'] == '1 other(s)' and s['rows'][1]['count'] == 2      # beyond "top"


# ---- classifier.json, migration, registration ----------------------------------------------------------------

def _migration(name='0025_classifier_dashboard'):
    path = os.path.join(REPO, 'rat-frontend', 'migrations', 'versions', f'{name}.py')
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# the migrations that store dashboard blocks, oldest first: after all of them, a database has the blocks of the files
DASHBOARD_MIGRATIONS = ('0025_classifier_dashboard', '0028_affiliate_price_comparison')


def test_the_migration_stores_the_blocks_of_the_classifier_files():
    latest = {}
    for name in DASHBOARD_MIGRATIONS:
        migration = _migration(name)
        latest.update({clf: migration.stored(block) for clf, block in migration.BLOCKS.items()})
    for name, stored in latest.items():
        manifest = reg.read_manifest(os.path.join(reg.default_dir(), name))
        assert manifest['dashboard'] == stored, name


def test_the_price_comparison_view_replaces_only_the_block_of_0025():
    # 0028 updates the affiliate block 0025 stored, and leaves one that was changed by hand alone
    old, new = _migration('0025_classifier_dashboard'), _migration('0028_affiliate_price_comparison')
    assert new.stored(new.OLD) == old.stored(old.BLOCKS['affiliate_links'])
    assert "AND (dashboard IS NULL OR dashboard = :old)" in open(new.__file__, encoding='utf-8').read()


def test_registration_stores_and_checks_the_block(app, tmp_path, result_types):
    block = {'result': {'kind': 'count'}}
    make_folder(tmp_path, 'with_block', dashboard=block)
    assert run(app, 'with_block', '--dir', str(tmp_path)).exit_code == 0
    with app.app_context():
        stored = Classifier.query.filter_by(name='with_block').one().dashboard
    assert cd.loads(stored)['result']['groups'] == cd.DEFAULT_COUNT_GROUPS
    assert 'with_block: up to date' in run(app, 'with_block', '--dir', str(tmp_path)).output
    make_folder(tmp_path, 'bad_block', dashboard={'result': {'kind': 'pie'}})
    r = run(app, 'bad_block', '--dir', str(tmp_path))
    assert r.exit_code == 1 and 'dashboard.result.kind must be one of' in r.output
    cleanup(app, 'with_block')


# ---- the dashboard --------------------------------------------------------------------------------------------

def test_the_dashboard_shows_the_kind_and_the_indicators(app, auth_client, make_study):
    sid = make_study(queries=1, results=4)
    block = cd.validate({
        'result': {'kind': 'count', 'label': 'Links per page', 'yes_no': {'yes': 'with links', 'no': 'without links'}},
        'indicators': [{'key': 'per_network', 'kind': 'counter', 'label': 'Networks', 'strip_prefix': 'aff_link_'}],
        'top_domains': {'where': {'min': 1}, 'label': 'Top domains with links'}})
    with app.app_context():
        study = db.session.get(Study, sid)
        study.users.append(User.query.filter_by(email='admin@example.com').first())
        clf = Classifier(name=f'links_{sid}', display_name=f'Links {sid}', dashboard=cd.dumps(block))
        db.session.add(clf)
        db.session.flush()
        study.classifier.append(clf)
        values = ['0', '0', '3', 'in process']
        networks = ['{}', '{}', '{"aff_link_amazon": 3}', None]
        mains = ['shop.org', 'blog.org', 'shop.org', 'shop.org']
        for r, value, net, main in zip(Result.query.filter_by(study_id=sid).order_by(Result.position), values,
                                       networks, mains):
            r.main = main
            db.session.add(ClassifierResult(classifier_id=clf.id, result_id=r.id, value=value, created_at=datetime.now()))
            if net is not None:
                db.session.add(ClassifierIndicator(classifier_id=clf.id, result_id=r.id, indicator='per_network',
                                                   value=net, created_at=datetime.now()))
        db.session.commit()
    page = auth_client.get(f'/{sid}/analysis').get_data(as_text=True)
    assert 'Links per page' in page and '3 items classified · 1 in process' in page
    assert '<strong>1 of 3</strong> (33.3%) with links, 2 without links.' in page
    assert 'Networks' in page and '<td>amazon</td>' in page
    assert 'data-chart=' in page and 'Trend' not in page
    # top domains of the results with at least one link: 1 of the 3 results of shop.org
    with app.app_context():
        card, = get_classifier_top_domains(db.session.get(Study, sid))
    assert card['label'] == 'Top domains with links' and card['matched'] == {'organic': 1, 'ai_sources': 0}
    item, = card['data']['standard_results']
    assert (item['domain'], item['count'], item['domain_total'], round(item['domain_share'], 1)) ==         ('shop.org', 1, 3, 33.3)
    assert 'Top domains with links' in page and 'Organic results: 1 result' in page and 'Of domain' in page
