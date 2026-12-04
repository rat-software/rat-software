"""
Design step 1 (custom.css, block "Components"): researcher pages use four kinds of buttons, one card frame
(coloured only with a meaning) and two sizes of card titles. Participant pages are not part of it.
"""
import os
import re

APP = os.path.join(os.path.dirname(__file__), '..', '..', 'rat-frontend', 'app')
TEMPLATES = os.path.join(APP, 'templates')
SKIP_DIRS = ('participants', 'surveys', 'assessments', 'security', 'email')

BUTTONS = {'btn-primary', 'btn-outline-secondary', 'btn-outline-danger', 'btn-danger', 'btn-success', 'btn-link',
           'btn-close', 'btn-close-white'}
CARD_FRAMES_WITH_MEANING = {'border-success', 'border-warning', 'border-danger'}


def _researcher_templates():
    for root, _, files in os.walk(TEMPLATES):
        if any(f'{os.sep}{d}' in root for d in SKIP_DIRS):
            continue
        for f in files:
            if f.endswith('.html'):
                yield os.path.relpath(os.path.join(root, f), TEMPLATES), open(os.path.join(root, f), encoding='utf-8').read()


def test_only_the_four_kinds_of_buttons():
    found = []
    for rel, src in _researcher_templates():
        for m in re.finditer(r'class_?=(["\'])([^"\']*\bbtn\b[^"\']*)\1', src):
            colours = {c for c in m.group(2).split() if re.match(r'btn-(outline-)?[a-z]+$', c)} - {'btn-sm', 'btn-lg', 'btn-group'}
            if colours - BUTTONS:
                found.append(f'{rel}: {m.group(2)}')
    assert found == [], found


def test_success_buttons_only_for_the_invitation():
    for rel, src in _researcher_templates():
        if rel.endswith('styleguide.html'):          # shows it as the example of the rule
            continue
        for m in re.finditer(r'btn-success', src):
            assert rel.endswith('study.html') and 'inviteBtn' in src[max(0, m.start() - 120):m.end()], rel


def test_cards_have_one_frame_coloured_only_with_a_meaning():
    found = []
    for rel, src in _researcher_templates():
        for m in re.finditer(r'<div\b[^>]*class="(card(?: [^"]*)?)"', src):
            extra = {c for c in m.group(1).split() if c.startswith(('border', 'shadow'))} - CARD_FRAMES_WITH_MEANING
            if extra:
                found.append(f'{rel}: {m.group(1)}')
    assert found == [], found


def test_card_titles_in_two_sizes():
    css = open(os.path.join(APP, 'static', 'custom.css'), encoding='utf-8').read()
    assert '.card-header, .rat-card-title, .crd-header-title {' in css
    assert '.rat-subcard-title, .card .card-title {' in css
    assert '.btn { font-weight: 600; }' in css


def test_pages_render(auth_client, study_id):
    for url in ('/dashboard', f'/study/{study_id}', f'/{study_id}/analysis'):
        html = auth_client.get(url).get_data(as_text=True)
        assert 'rat-card-title' in html or 'crd-header-title' in html, url
        assert 'btn-outline-info' not in html and 'btn-outline-success' not in html, url


def test_every_card_has_the_same_frame_also_on_participant_pages():
    # local test 2026-12-04: participant, survey and assessment pages had cards without a frame (border-0), with a
    # blue or grey frame, and the launch card a 2 px frame; now one frame everywhere, coloured only with a meaning
    found = []
    for root, _, files in os.walk(TEMPLATES):
        for f in files:
            if not f.endswith('.html'):
                continue
            src = open(os.path.join(root, f), encoding='utf-8').read()
            for m in re.finditer(r'<(?:div|form|section)\b([^>]*)class="(card(?: [^"]*)?)"([^>]*)>', src):
                extra = {c for c in m.group(2).split() if c.startswith('border')} - CARD_FRAMES_WITH_MEANING
                style = re.search(r'style="([^"]*)"', m.group(1) + m.group(3))
                if extra or (style and 'border' in style.group(1)):
                    found.append(f'{f}: {m.group(0)[:100]}')
    assert found == [], found
    css = open(os.path.join(APP, 'static', 'custom.css'), encoding='utf-8').read()
    assert 'border: 1px solid var(--rat-border-card) !important;' in css     # also over shadow-sm / border-0


def test_static_files_carry_their_version(app, client):
    # after an update the browser must load the new CSS, not its cached copy
    html = client.get('/login').get_data(as_text=True)
    assert re.search(r'/static/custom\.css\?v=\d+"', html)
    with app.test_request_context():
        from flask import url_for
        assert url_for('static', filename='no-such-file.css') == '/static/no-such-file.css'   # missing file: no version
