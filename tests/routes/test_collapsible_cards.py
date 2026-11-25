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
