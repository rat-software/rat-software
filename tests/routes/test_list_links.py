"""
Study names in lists look like links (local test 2026-11-25): link colour, underline and row highlight on hover
(.rat-list-link / .rat-list-row in custom.css) on the dashboard and in the study lists.
"""
import os

TEMPLATES = os.path.join(os.path.dirname(__file__), '..', '..', 'rat-frontend', 'app', 'templates')
STATIC = os.path.join(os.path.dirname(__file__), '..', '..', 'rat-frontend', 'app', 'static')


def test_dashboard_study_names_are_recognisable_links(auth_client, study_id):
    html = auth_client.get('/dashboard').get_data(as_text=True)
    assert f'class="rat-list-link" href="/study/{study_id}"' in html
    assert 'rat-list-row' in html
    assert 'class="text-dark fw-bold" href="/study/' not in html


def test_study_lists_use_the_same_link_style():
    for rel in ('studies/studies.html', 'query_sampler/qs_studies.html'):
        src = open(os.path.join(TEMPLATES, *rel.split('/')), encoding='utf-8').read()
        assert 'class="stretched-link rat-list-link"' in src, rel


def test_hover_styles():
    css = open(os.path.join(STATIC, 'custom.css'), encoding='utf-8').read()
    assert '.rat-list-link:hover' in css and 'text-decoration: underline' in css
    assert '.rat-list-row:hover' in css
    assert 'a.text-dark:not(.btn)' in css
