"""
Help at the 8 spots without any explanation (audit 2026-11-26): whole search queries and queries per participant,
the LLM task dialog, the LLM switch, "Group by Key" in the analysis, the advanced options switch, the import preview,
the archive option of the export and the URL filter page.
"""
import os
import re

import pytest

from app.utils.help_texts import HELP

NEW = ['study.whole_queries', 'study.queries_per_participant', 'study.advanced', 'llm.base_url', 'llm.api_key',
       'llm.model', 'llm.prompt', 'llm.max_input', 'study.import_preview', 'export.archive', 'analysis.group_by_key']
DOCS = os.path.join(os.path.dirname(__file__), '..', '..', 'rat-frontend', 'docs')
TEMPLATES = os.path.join(os.path.dirname(__file__), '..', '..', 'rat-frontend', 'app', 'templates')


def _anchors(page):
    text = open(os.path.join(DOCS, page + '.md'), encoding='utf-8').read()
    return {re.sub(r'[^a-z0-9 -]', '', h.strip().lower()).replace(' ', '-') for h in re.findall(r'^#+ (.+)$', text, re.M)}


@pytest.mark.parametrize('key', NEW)
def test_new_help_texts_link_to_an_existing_heading(key):
    text, target = HELP[key]
    assert 40 <= len(text) <= 330, key                                  # short enough for a bubble
    page, anchor = target.split('#')
    assert anchor in _anchors(page), target


def test_the_api_key_text_says_how_the_key_is_kept():
    assert 'encrypted' in HELP['llm.api_key'][0] and 'no export' in HELP['llm.api_key'][0]


@pytest.mark.parametrize('template, keys', [
    ('studies/study.html', ['study.whole_queries', 'study.queries_per_participant', 'study.advanced', 'study.llm',
                            'llm.base_url', 'llm.api_key', 'llm.model', 'llm.prompt', 'llm.max_input']),
    ('analysis/analysis.html', ['analysis.group_by_key']),
    ('studies/preview_import.html', ['study.import_preview']),
    ('exports/assessment_export.html', ['export.archive']),
    ('studies/url_filters.html', ['study.url_filters']),
])
def test_the_spots_have_their_help(template, keys):
    src = open(os.path.join(TEMPLATES, template), encoding='utf-8').read()
    for key in keys:
        assert f"{{{{ help('{key}') }}}}" in src, (template, key)


def test_study_page_renders_the_new_help(auth_client, study_id):
    page = auth_client.get(f'/study/{study_id}').get_data(as_text=True)
    for key in ('study.whole_queries', 'study.advanced', 'llm.api_key', 'llm.prompt'):
        assert HELP[key][0][:30].replace("'", '&#39;') in page or HELP[key][0][:30] in page, key
