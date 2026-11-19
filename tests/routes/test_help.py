"""
Help texts and help pages (app/utils/help_texts.py, rat-frontend/docs): every key used in a template exists,
every entry is used, every linked page and heading exists, and the pages render.
"""
import os
import re

import markdown
import pytest

from app.utils.help_texts import HELP

ROOT = os.path.join(os.path.dirname(__file__), '..', '..', 'rat-frontend')
TEMPLATES = os.path.join(ROOT, 'app', 'templates')
DOCS = os.path.join(ROOT, 'docs')


def _templates():
    for root, _, files in os.walk(TEMPLATES):
        for f in files:
            if f.endswith('.html'):
                yield os.path.join(root, f), open(os.path.join(root, f), encoding='utf-8').read()


def _used_keys():
    keys = set()
    for _, text in _templates():
        keys |= set(re.findall(r"help(?:_text)?\('([a-z_.]+)'", text))
        keys |= set(re.findall(r"help_key='([a-z_.]+)'", text))
    return keys


def _anchors(page):
    html = markdown.markdown(open(os.path.join(DOCS, page + '.md'), encoding='utf-8').read(), extensions=['toc'])
    return set(re.findall(r'<h[1-6] id="([^"]+)"', html))


def test_every_used_key_exists_and_every_entry_is_used():
    used = _used_keys()
    assert used - set(HELP) == set(), 'keys used in templates but missing in help_texts.py'
    assert set(HELP) - used == set(), 'entries in help_texts.py that no template uses'


@pytest.mark.parametrize('key', sorted(HELP))
def test_help_links_point_to_existing_pages_and_headings(key):
    text, target = HELP[key]
    assert text.strip() and len(text) < 400
    if target:
        page, _, anchor = target.partition('#')
        assert os.path.isfile(os.path.join(DOCS, page + '.md')), target
        if anchor:
            assert anchor in _anchors(page), target


def test_links_between_help_pages_work():
    pages = {f[:-3] for f in os.listdir(DOCS) if f.endswith('.md')}
    for page in pages:
        text = open(os.path.join(DOCS, page + '.md'), encoding='utf-8').read()
        for target, anchor in re.findall(r'\]\(([A-Za-z0-9_-]+)\.md(?:#([A-Za-z0-9_-]+))?\)', text):
            assert target in pages, (page, target)
            if anchor:
                assert anchor in _anchors(target), (page, target, anchor)


def test_summary_lists_every_page():
    summary = open(os.path.join(DOCS, 'SUMMARY.md'), encoding='utf-8').read()
    listed = set(re.findall(r'\(([A-Za-z0-9_-]+)\.md\)', summary))
    pages = {f[:-3] for f in os.listdir(DOCS) if f.endswith('.md')} - {'SUMMARY'}
    assert listed == pages


def test_help_pages_render(client):
    r = client.get('/help')
    assert r.status_code == 200 and 'RAT documentation' in r.get_data(as_text=True)
    page = client.get('/help/glossary').get_data(as_text=True)
    assert 'id="live-link-mode"' in page and 'href="/help/glossary"' in page
    assert client.get('/help/does-not-exist').status_code == 404
    assert client.get('/help/..%2F..%2Fconfig').status_code == 404


def test_help_button_shows_text_and_link(app):
    from app.utils.help_texts import help_button
    with app.test_request_context('/'):
        html = str(help_button('study.consent'))
    assert 'data-bs-toggle="popover"' in html and '/help/participants#consent' in html and 'aria-label="Help:' in html
