"""
Collapsible cards on researcher pages (static/rat-cards.js): the pages with several cards switch it on with
<body data-rat-cards>; participant pages and single forms do not. The study title card stays open.
"""
import os

STATIC = os.path.join(os.path.dirname(__file__), '..', '..', 'rat-frontend', 'app', 'static')


def _body_tag(html):
    start = html.index('<body')
    return html[start:html.index('>', start) + 1]


def test_researcher_pages_switch_it_on(auth_client, study_id):
    for url in (f'/study/{study_id}', '/dashboard', f'/{study_id}/analysis'):
        r = auth_client.get(url)
        assert r.status_code == 200, url
        html = r.get_data(as_text=True)
        assert 'data-rat-cards' in _body_tag(html), url
        assert 'rat-cards.js' in html, url


def test_study_title_card_stays_open(auth_client, study_id):
    html = auth_client.get(f'/study/{study_id}').get_data(as_text=True)
    exempt = html.index('data-rat-no-collapse')
    card_start = html.rindex('<div class="card', 0, exempt)
    assert '<h2' in html[card_start:card_start + 600] and 'Route Test Study' in html[card_start:card_start + 600]


def test_participant_pages_do_not(client, study_id):
    html = client.get(f'/join/{study_id}').get_data(as_text=True)
    assert 'data-rat-cards' not in _body_tag(html)


def test_single_forms_do_not(auth_client):
    html = auth_client.get('/study/new').get_data(as_text=True)
    assert 'data-rat-cards' not in _body_tag(html)


def test_script_rules():
    js = open(os.path.join(STATIC, 'rat-cards.js'), encoding='utf-8').read()
    assert "hasAttribute('data-rat-cards')" in js                 # only where switched on
    assert 'data-rat-no-collapse' in js and '.modal' in js         # exceptions
    assert "addEventListener('invalid'" in js                      # an invalid field opens its card
    assert "setAttribute('aria-expanded'" in js and "'tabindex', '0'" in js   # keyboard and screen readers
    assert 'localStorage' in js and 'try {' in js                  # remembered, never breaks the page
    css = open(os.path.join(STATIC, 'custom.css'), encoding='utf-8').read()
    assert '.rat-card-closed > :not(.rat-card-path):not(.rat-card-toggle)' in css
    tour = open(os.path.join(STATIC, 'rat-tour.js'), encoding='utf-8').read()
    assert 'window.ratCards.reveal' in tour                         # the tour opens a collapsed card


def test_opening_a_card_does_not_highlight_its_content():
    """A quick double click on a heading selected text, and the opened content showed up highlighted."""
    js = open(os.path.join(STATIC, 'rat-cards.js'), encoding='utf-8').read()
    assert 'function clearSelectionIn(card)' in js
    assert js.index('clearSelectionIn(entry.card);') < js.index("entry.card.classList.toggle('rat-card-closed', closed);")
    assert "addEventListener('show.bs.collapse'" in js                  # Bootstrap cards too
    assert 'e.detail > 1' in js                                           # no word / line selection by multi-click
    css = open(os.path.join(STATIC, 'custom.css'), encoding='utf-8').read()
    assert '.rat-card-toggle, .card-header[data-bs-toggle="collapse"] { user-select: none;' in css


def test_a_link_into_a_collapsed_card_opens_it():
    js = open(os.path.join(STATIC, 'rat-cards.js'), encoding='utf-8').read()
    assert "window.addEventListener('hashchange', revealHash);" in js


def test_tour_waits_for_the_scroll_before_placing_the_hint():
    """
    Local test 2026-11-26: the tour scrolled to a card and right back up. The hint was shown after a fixed delay and
    the page was scrolled to it before Bootstrap had placed it (still at the top of the page).
    """
    tour = open(os.path.join(STATIC, 'rat-tour.js'), encoding='utf-8').read()
    assert 'function scrollSettled()' in tour and 'scrollSettled().then(' in tour
    assert "addEventListener('shown.bs.popover'" in tour                    # scroll to the hint only once placed
    assert tour.index("addEventListener('shown.bs.popover'") < tour.index('tip.scrollIntoView')
    assert 'mine !== run' in tour                                           # a quick "Next" cancels the older step


def test_a_new_tour_ends_the_running_one():
    # local test 2026-12-09: "Page tour" clicked while a tour ran started a second one on top of it
    tour = open(os.path.join(STATIC, 'rat-tour.js'), encoding='utf-8').read()
    assert 'if (running) running();' in tour
    assert 'running = end;' in tour and 'if (running === end) running = null;' in tour
    assert tour.index('if (running) running();') < tour.index('running = end;')


def test_keyboard_focus_and_help_icons_look_the_same_everywhere():
    css = open(os.path.join(STATIC, 'custom.css'), encoding='utf-8').read()
    # 14.11: buttons get the same blue frame as links (Bootstrap's .btn:focus removed the outline)
    assert '.btn:focus-visible, .navbar-toggler:focus-visible, .btn-close:focus-visible { outline: var(--rat-focus);' in css
    # 14.18: the question marks have one size, also next to headings (before: .9em grew with the heading)
    assert '.rat-help { color: var(--rat-icon); font-size: .9rem;' in css


def test_analysis_page_buttons_follow_the_button_rules():
    # local test 2026-12-09: "Retry Errors" was dark text on dark blue (btn-primary text-dark); neither it nor
    # "Export Report" is a main action (dark blue = upload, import, create)
    page = open(os.path.join(STATIC, '..', 'templates', 'analysis', 'analysis.html'), encoding='utf-8').read()
    assert 'text-dark shadow-sm' not in page
    assert '<button type="submit" class="btn btn-outline-secondary">' in page
    assert 'class="btn btn-outline-secondary">\n      <i class="fa-solid fa-file-export me-2"></i> Export Report' in page.replace('\r\n', '\n')
    assert 'Max Tokens' not in page and 'Max. answer length (tokens)' in page
