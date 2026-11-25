"""
One hover system for the whole app (custom.css, block "Hover and focus"): one colour family as variables, one
speed, four patterns: clickable rows (study lists, static/rat-rows.js), text links, collapsible headings, icons.
The scattered page rules (Bootstrap blue #0d6efd, grey card headers) are gone.
"""
import os
import re

APP = os.path.join(os.path.dirname(__file__), '..', '..', 'rat-frontend', 'app')
TEMPLATES = os.path.join(APP, 'templates')
STATIC = os.path.join(APP, 'static')


def _read(*parts):
    return open(os.path.join(*parts), encoding='utf-8').read()


def test_dashboard_rows_are_clickable_with_an_arrow(auth_client, study_id):
    html = auth_client.get('/dashboard').get_data(as_text=True)
    assert f'class="rat-list-link" href="/study/{study_id}"' in html
    assert 'rat-list-row' in html and 'rat-row-go' in html
    assert 'rat-rows.js' in html


def test_study_lists_are_clickable_tables():
    for rel in ('studies/studies.html', 'query_sampler/qs_studies.html'):
        src = _read(TEMPLATES, *rel.split('/'))
        assert 'rat-list-table' in src and 'class="stretched-link rat-list-link"' in src, rel


def test_one_system_of_variables_and_patterns():
    css = _read(STATIC, 'custom.css')
    for var in ('--rat-primary', '--rat-link', '--rat-hover-bg', '--rat-dur', '--rat-focus'):
        assert var + ':' in css, var
    assert '.rat-list-row.rat-row-clickable:hover' in css                       # 1 rows
    assert 'a:hover { text-decoration-color: currentColor; }' in css            # 2 links
    assert '.rat-card-toggle:hover, .config-section-header:hover' in css       # 3 headings
    assert '.tooltip-icon:hover { color: var(--rat-primary); }' in css or 'tooltip-icon:hover { color: var(--rat-primary)' in css
    assert 'prefers-reduced-motion' in css


def test_no_scattered_hover_rules_left():
    for root, _, files in os.walk(TEMPLATES):
        for f in files:
            if not f.endswith('.html'):
                continue
            src = _read(root, f)
            for m in re.finditer(r'[^{}]*:hover[^{]*\{[^}]*\}', src):
                rule = m.group(0)
                assert '#0d6efd' not in rule, (f, rule.strip()[:80])
                assert 'config-section-header' not in rule, (f, rule.strip()[:80])


def test_row_script_rules():
    js = _read(STATIC, 'rat-rows.js')
    assert "'.rat-list-row, .rat-list-table > tbody > tr'" in js
    assert 'e.target.closest(INTERACTIVE)' in js                               # buttons in the row keep working
    assert 'e.ctrlKey || e.metaKey' in js and 'auxclick' in js                 # new tab like on a link


def test_no_text_link_blocks_the_hover():
    """A text link must not force or remove the underline itself (then the hover shows nothing): only buttons,
    tabs and the like may use these utilities. Covers class="..." and class='...' (links built in JavaScript)."""
    blocking = {'text-decoration-underline', 'text-decoration-none'}
    exempt = {'btn', 'nav-link', 'dropdown-item', 'page-link', 'navbar-brand', 'list-group-item', 'badge'}
    found = []
    for root, _, files in os.walk(TEMPLATES):
        for f in files:
            if not f.endswith('.html'):
                continue
            src = _read(root, f)
            for m in re.finditer(r'<a\b[^>]*\bclass=(["\'])(.*?)\1', src, re.S):
                classes = set(m.group(2).split())
                if classes & blocking and not classes & exempt:
                    found.append(f'{f}: {m.group(0)[:90]}')
    assert found == [], found


def test_expand_and_collapse_all_are_buttons():
    js = _read(STATIC, 'rat-cards.js')
    assert 'btn btn-sm btn-outline-secondary" data-rat-cards="open"' in js
    assert 'btn btn-sm btn-outline-secondary" data-rat-cards="close"' in js
    assert 'btn-link' not in js
