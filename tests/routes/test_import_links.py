"""
Import of results: links inside the search engine ("/s?tbm=map&...", exported by older extension versions)
are no web pages and are left out; protocol-relative links and own data without a scheme get https.
"""
from app.views.study import web_address


def test_real_web_addresses_are_kept():
    assert web_address('https://example.org/a?b=1') == 'https://example.org/a?b=1'
    assert web_address(' http://example.org ') == 'http://example.org'


def test_engine_internal_links_are_left_out():
    for value in ('/s?tbm=map&gs_ri=maps&suggest=p', '/maps/place/x', '?q=tee', '#top', '', None, float('nan'),
                  'not a link', 'javascript'):
        assert web_address(value) == '', value


def test_missing_scheme_gets_https():
    assert web_address('//cdn.example.org/x') == 'https://cdn.example.org/x'
    assert web_address('example.org/page') == 'https://example.org/page'


def test_a_host_needs_a_dot():
    """A missing link written as text ("//null", "https://null/") is no web page (DNS errors in the backend)."""
    for value in ('https://null/', '//null', 'https://undefined/x', 'http://localhost/'):
        assert web_address(value) == '', value
    assert web_address('https://de.wikipedia.org/wiki/Kaffee') == 'https://de.wikipedia.org/wiki/Kaffee'
