"""
Help pages: the Markdown files in rat-frontend/docs, shown inside RAT at /help/<page>.

The same files can be synchronised to the GitBook knowledge base (GitBook Git Sync, see .gitbook.yaml), so the
help in RAT and the public documentation are one text that changes together with the code.
SUMMARY.md gives the order of the pages (GitBook format).
"""
import os
import re
from functools import lru_cache

import markdown
from flask import abort, render_template, url_for
from markupsafe import Markup

from .. import app

DOCS = os.path.join(os.path.dirname(app.root_path), 'docs')
PAGE_NAME = re.compile(r'^[A-Za-z0-9_-]+$')


def page_path(page):
    if not PAGE_NAME.match(page or ''):
        return None
    path = os.path.join(DOCS, page + '.md')
    return path if os.path.isfile(path) else None


def contents():
    """[(title, page)] in the order of SUMMARY.md."""
    try:
        text = open(os.path.join(DOCS, 'SUMMARY.md'), encoding='utf-8').read()
    except OSError:
        return []
    return [(t, p) for t, p in re.findall(r'\[([^\]]+)\]\(([A-Za-z0-9_-]+)\.md\)', text)]


def _links(html):
    """Links between the Markdown files (page.md#anchor) become links to /help/page#anchor."""
    def repl(m):
        page, anchor = m.group(1), m.group(2) or ''
        return f'href="{url_for("help_page", page=page)}{anchor}"'
    return re.sub(r'href="([A-Za-z0-9_-]+)\.md(#[A-Za-z0-9_-]+)?"', repl, html)


@lru_cache(maxsize=64)
def _render(path, mtime):
    text = open(path, encoding='utf-8').read()
    md = markdown.Markdown(extensions=['tables', 'toc', 'fenced_code', 'sane_lists'])
    html = md.convert(text)
    title = re.search(r'^#\s+(.+)$', text, re.M)
    return html, (title.group(1).strip() if title else 'Help'), md.toc_tokens


def render_page(page):
    path = page_path(page)
    if not path:
        return None
    html, title, toc = _render(path, os.path.getmtime(path))
    return _links(html), title, toc


@app.route('/help')
@app.route('/help/<page>')
def help_page(page='README'):
    out = render_page(page)
    if out is None:
        abort(404)
    html, title, toc = out
    return render_template('help/page.html', html=Markup(html), title=title, page=page,
                           pages=contents(), toc=toc)
