"""
Unit tests for the affiliate_links classifier:
rat-backend/classifier/classifiers/affiliate_links/libs/LinkExtractor.py,
its config files (config/affiliate_networks.json, config/price_comparison_sites.json)
and affiliate_links.py.

Covers: config consistency (every example link matches its own network),
        get_affiliate_network() for individual networks and look-alike URLs,
        get_price_comparison_site(), extract_affiliate_links() (rel handling,
        URL resolution, sponsored links of unknown networks, de-duplication,
        relative links), getTextLength(), and AffiliateLinks.get_indicators() /
        process_result().

No test performs network requests: resolve_redirects() is always patched, and its own
tests patch requests.head / requests.get.
"""
import base64
import importlib.util
import json
import os
import sys
import types
import unittest
from unittest.mock import MagicMock, patch

_AFFILIATE_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    'rat-backend', 'classifier', 'classifiers', 'affiliate_links',
)
_CONFIG_DIR = os.path.join(_AFFILIATE_DIR, 'config')
sys.path.insert(0, os.path.join(_AFFILIATE_DIR, 'libs'))

import LinkExtractor  # noqa: E402
from bs4 import BeautifulSoup  # noqa: E402

from LinkExtractor import (  # noqa: E402
    GL_OPERATIONS,
    SPONSORED_UNKNOWN,
    check_rel,
    extract_affiliate_links,
    get_rel_values,
    get_masked_link_table,
    get_masked_links,
    is_masked_redirect_link,
    is_redirect_path_link,
    is_same_site,
    get_affiliate_network,
    get_price_comparison_site,
    getTextLength,
    is_affiliate_link_regexp,
)


def _load_affiliate_links_module():
    """
    Import affiliate_links.py with a stub `classifier` module.

    affiliate_links.py does `from classifier import *`, which would pull in the
    classifier framework (Flask, lib_helper, ...). The stub only provides the
    Classifier base class; sys.modules is restored afterwards so other tests
    are not affected.
    """
    stub = types.ModuleType('classifier')
    stub.Classifier = type('Classifier', (), {})
    stub.__all__ = ['Classifier']
    spec = importlib.util.spec_from_file_location(
        'affiliate_links_classifier', os.path.join(_AFFILIATE_DIR, 'affiliate_links.py'))
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {'classifier': stub}):
        spec.loader.exec_module(module)
    return module


AffiliateLinks = _load_affiliate_links_module().AffiliateLinks

_PAGE_URL = 'https://www.example-blog.com/best-backpacks/'


def _page(body: str) -> str:
    return f'<html><head><title>Test</title></head><body>{body}</body></html>'


def _extract(html: str, page_url=_PAGE_URL, resolved=None):
    """
    Run extract_affiliate_links() with resolve_redirects() patched.

    Args:
        resolved (dict): Maps links to their final target (str) or to their redirect
            steps after the link (list, ending with the final target); links not in it
            do not redirect (like an unreachable link).

    Returns:
        tuple: (affiliate links, the resolve_redirects mock)
    """
    resolved = resolved or {}

    def chain(link):
        steps = resolved.get(link, [])
        return (link,) + tuple([steps] if isinstance(steps, str) else steps)

    with patch.object(LinkExtractor, 'resolve_redirects', side_effect=chain) as mock_resolve:
        links = extract_affiliate_links(html, page_url)
    return links, mock_resolve


# ─────────────────────────────────────────────────────────────────────────────
# Config files
# ─────────────────────────────────────────────────────────────────────────────

class TestAffiliateNetworksConfig(unittest.TestCase):

    def setUp(self):
        with open(os.path.join(_CONFIG_DIR, 'affiliate_networks.json'), encoding='utf-8') as f:
            self.networks = json.load(f)

    def test_every_network_has_required_fields(self):
        for network in self.networks:
            with self.subTest(network=network.get('key')):
                for field in ('key', 'name', 'pattern', 'examples'):
                    self.assertIn(field, network)
                self.assertTrue(network['examples'], 'at least one example link is required')

    def test_network_keys_are_unique(self):
        keys = [network['key'] for network in self.networks]
        self.assertEqual(len(keys), len(set(keys)))

    def test_network_keys_are_not_reserved(self):
        # SPONSORED_UNKNOWN is assigned by the extractor and must not be a configured network
        self.assertNotIn(SPONSORED_UNKNOWN, [network['key'] for network in self.networks])

    def test_every_example_is_detected_as_its_own_network(self):
        # Patterns are tried in list order, so an example must not be claimed by an
        # earlier network either
        for network in self.networks:
            for example in network['examples']:
                with self.subTest(network=network['key'], example=example):
                    self.assertEqual(get_affiliate_network(example), network['key'])


class TestRedirectPathsConfig(unittest.TestCase):

    def test_redirect_paths_are_single_path_segments(self):
        with open(os.path.join(_CONFIG_DIR, 'redirect_paths.json'), encoding='utf-8') as f:
            paths = json.load(f)
        self.assertTrue(paths)
        for path in paths:
            with self.subTest(path=path):
                self.assertIsInstance(path, str)
                self.assertTrue(path.strip('/'))
                self.assertNotIn('/', path.strip('/'))


class TestPriceComparisonSitesConfig(unittest.TestCase):

    def setUp(self):
        with open(os.path.join(_CONFIG_DIR, 'price_comparison_sites.json'), encoding='utf-8') as f:
            self.sites = json.load(f)

    def test_every_site_has_required_fields(self):
        for site in self.sites:
            with self.subTest(site=site.get('key')):
                for field in ('key', 'name', 'domains'):
                    self.assertIn(field, site)
                self.assertTrue(site['domains'])

    def test_site_keys_are_unique(self):
        keys = [site['key'] for site in self.sites]
        self.assertEqual(len(keys), len(set(keys)))

    def test_every_domain_is_detected_as_its_own_site(self):
        for site in self.sites:
            for domain in site['domains']:
                with self.subTest(site=site['key'], domain=domain):
                    self.assertEqual(get_price_comparison_site(f'https://{domain}/'), site['key'])


# ─────────────────────────────────────────────────────────────────────────────
# get_affiliate_network
# ─────────────────────────────────────────────────────────────────────────────

class TestGetAffiliateNetwork(unittest.TestCase):

    def test_empty_link_returns_none(self):
        self.assertIsNone(get_affiliate_network(''))
        self.assertIsNone(get_affiliate_network(None))

    def test_plain_link_returns_none(self):
        self.assertIsNone(get_affiliate_network('https://www.example.com/product/123'))

    def test_is_affiliate_link_regexp_matches_get_affiliate_network(self):
        self.assertTrue(is_affiliate_link_regexp('https://amzn.to/3xyz'))
        self.assertFalse(is_affiliate_link_regexp('https://www.example.com/'))

    def test_detected_links(self):
        cases = [
            ('https://www.amazon.de/s?tag=pcmo03-21&field-keywords=ASUS', 'amazon'),
            ('https://amzn.to/4trjEqL', 'amazon'),
            ('https://geni.us/DtTAZ', 'geniuslink'),
            ('https://redirect.affilizz.com/o_y1p7_f3d5b015?location=https%3A%2F%2Fwww.imtest.de%2F', 'affilizz'),
            ('https://www.testberichte.de/d/link/elinker.php?pp=abc&pa=2&url=lxxtw%3E33', 'testberichte'),
            ('https://www.finanztip.de/ext/norwegian-kreditkarte-ratgeber-web/', 'finanztip'),
            ('https://tools.finanztip.de/track/?linkcode=norwegian-kreditkarte-ratgeber-web&type=redir', 'finanztip'),
            ('https://tools.finanztip.de/track/?pos=box&linkcode=awa7-kreditkarte-ratgeber-web', 'finanztip'),
            ('https://www.freiepresse.de/erfahrungen/go/easybank/creditcard', 'gl_operations'),
            ('https://freiepresse.de/erfahrungen/go/n26-studentenkonto/checkingaccount', 'gl_operations'),
            ('https://www.blick.de/erfahrungen/go/comdirect/stocks', 'gl_operations'),
            ('https://www.blick.de/vergleich/go/hostinger/', 'gl_operations'),
            ('https://www.booking.com/index.html?aid=888668', 'booking'),
            ('https://secure.booking.com/book.html?hotel_id=1&aid=1234567', 'booking'),
            ('http://www.getyourguide.de/?partner_id=6V416PU', 'getyourguide'),
            ('https://www.getyourguide.com/berlin-l17/?cmp=x&partner_id=ABC123', 'getyourguide'),
            ('https://www.getyourguide.co.uk/?partner_id=ABC123', 'getyourguide'),
            ('https://alnk.to/dAq9zai', 'avantlink'),
            ('https://classic.avantlink.com/click.php?shortened_url_id=dAq9zai', 'avantlink'),
            ('https://www.avantlink.com/click.php?tt=cl&mi=123', 'avantlink'),
            ('https://backcountry.tnu8.net/raEnzv', 'impact'),
            ('https://troubadour.pxf.io/LX2DOM', 'impact'),
            ('https://timbuk2.sjv.io/JK0XbQ', 'impact'),
            ('https://ablecarry.com/?sca_ref=4360360.h6Git95ShK', 'uppromote'),
            ('https://blackember.com?rfsn=3890322.da0734', 'refersion'),
            ('https://shrsl.com/35gv3', 'shareasale'),
            ('https://www.awin1.com/cread.php?awinmid=96147&awinaffid=893963', 'awin'),
            ('https://www.ebay.de/itm/397251544561?mkevt=1&mkcid=1&campid=5338841839', 'ebay'),
        ]
        for link, expected in cases:
            with self.subTest(link=link):
                self.assertEqual(get_affiliate_network(link), expected)

    def test_look_alike_hosts_are_not_detected(self):
        links = [
            'https://geni.us.example.com/x',
            'https://www.example.com/?u=https://geni.us/x',
            'https://www.affilizz.com/',
            'https://redirect.affilizz.com.example.com/x',
            'https://testberichte.de.example.com/d/link/elinker.php',
            'https://alnk.to.example.com/x',
            'https://avantlink.com.example.com/click.php',
            'https://tnu8.net.example.com/',
        ]
        for link in links:
            with self.subTest(link=link):
                self.assertIsNone(get_affiliate_network(link))

    def test_other_finanztip_pages_are_not_detected(self):
        for link in ('https://www.finanztip.de/kreditkarten/kreditkarte-studenten/',
                     'https://www.finanztip.de/ext/',
                     'https://www.finanztip.de/kreditkarten/ext/norwegian/',
                     'https://tools.finanztip.de/track/?pos=box',
                     'https://tools.finanztip.de/rechner/?linkcode=x',
                     'https://finanztip.de.example.com/ext/norwegian/'):
            with self.subTest(link=link):
                self.assertIsNone(get_affiliate_network(link))

    def test_other_testberichte_pages_are_not_detected(self):
        self.assertIsNone(get_affiliate_network(
            'https://www.testberichte.de/testsieger/level3_camping_rucksaecke_869.html'))
        self.assertIsNone(get_affiliate_network('https://www.testberichte.de/d/datenschutz.html'))

    def test_other_booking_and_getyourguide_links_are_not_detected(self):
        for link in ('https://www.booking.com/hotel/de/example.de.html',
                     # aid=304142 is the default aid of Booking.com itself (no partner)
                     'https://www.booking.com/index.html?aid=304142',
                     'https://www.booking.com/index.html?label=x&aid=304142&sid=1',
                     'https://www.booking.com/index.html?said=888668',
                     'https://booking.com.example.com/?aid=888668',
                     'https://www.example.com/?aid=888668',
                     'https://www.getyourguide.de/berlin-l17/',
                     'https://www.getyourguide.de/?xpartner_id=ABC123',
                     'https://getyourguide.de.example.com/?partner_id=ABC123'):
            with self.subTest(link=link):
                self.assertIsNone(get_affiliate_network(link))

    def test_booking_aid_starting_with_default_aid_is_detected(self):
        self.assertEqual(get_affiliate_network('https://www.booking.com/?aid=3041425'), 'booking')

    def test_sca_ref_must_be_a_query_parameter(self):
        self.assertIsNone(get_affiliate_network('https://www.example.com/?xsca_ref=1'))


# ─────────────────────────────────────────────────────────────────────────────
# resolve_redirects / match_redirect_chain
# ─────────────────────────────────────────────────────────────────────────────

def _response(status_code=200, location=None):
    """A streamed requests response; redirects carry a Location header."""
    response = MagicMock(status_code=status_code)
    response.headers = {'location': location} if location is not None else {}
    response.__enter__.return_value = response
    return response


class TestResolveRedirects(unittest.TestCase):

    def setUp(self):
        LinkExtractor.resolve_redirects.cache_clear()

    def tearDown(self):
        LinkExtractor.resolve_redirects.cache_clear()

    def _resolve(self, link, responses):
        """
        Run resolve_redirects() with requests.get patched.

        Args:
            responses (dict): Maps URLs to a response or an exception; other URLs answer 200.
        """
        def get(url, **kwargs):
            answer = responses.get(url, _response())
            if isinstance(answer, Exception):
                raise answer
            return answer

        with patch.object(LinkExtractor.requests, 'get', side_effect=get) as mock_get, \
                patch.object(LinkExtractor.requests, 'head') as mock_head:
            chain = LinkExtractor.resolve_redirects(link)
        mock_head.assert_not_called()
        return chain, mock_get

    def test_redirects_are_followed_step_by_step_with_get(self):
        link = 'https://blog.example/camperdays'
        awin = 'https://www.awin1.com/cread.php?awinmid=52889&awinaffid=393079'
        shop = 'https://www.camperdays.de/?nsctrid=v01'
        chain, mock_get = self._resolve(link, {link: _response(307, awin), awin: _response(302, shop)})
        self.assertEqual(chain, (link, awin, shop))
        self.assertEqual([c.args[0] for c in mock_get.call_args_list], [link, awin, shop])
        for c in mock_get.call_args_list:
            self.assertEqual(c.kwargs, {'allow_redirects': False, 'timeout': 1, 'stream': True})

    def test_all_redirect_status_codes(self):
        for status in (301, 302, 303, 307, 308):
            with self.subTest(status=status):
                LinkExtractor.resolve_redirects.cache_clear()
                chain, _ = self._resolve('https://short.example/a',
                                         {'https://short.example/a': _response(status, 'https://target.example/')})
                self.assertEqual(chain, ('https://short.example/a', 'https://target.example/'))

    def test_link_without_redirect(self):
        for response in (_response(200), _response(404), _response(403), _response(304, 'https://x.example/'),
                         _response(302)):
            with self.subTest(status=response.status_code, headers=response.headers):
                LinkExtractor.resolve_redirects.cache_clear()
                chain, _ = self._resolve('https://short.example/a', {'https://short.example/a': response})
                self.assertEqual(chain, ('https://short.example/a',))

    def test_relative_location(self):
        chain, _ = self._resolve('https://blog.example/go/shop',
                                 {'https://blog.example/go/shop': _response(301, '/go/shop/')})
        self.assertEqual(chain, ('https://blog.example/go/shop', 'https://blog.example/go/shop/'))

    def test_utf8_location(self):
        # requests decodes headers as Latin-1
        location = 'https://shop.example/küche'.encode('utf8').decode('latin1')
        chain, _ = self._resolve('https://short.example/a',
                                 {'https://short.example/a': _response(302, location)})
        self.assertEqual(chain[-1], 'https://shop.example/küche')

    def test_timeout_keeps_steps_reached_so_far(self):
        link = 'https://blog.example/camperdays'
        awin = 'https://www.awin1.com/cread.php?awinmid=52889&awinaffid=393079'
        nonstop = 'https://a.nonstoppartner.net/a/?i=click'
        chain, _ = self._resolve(link, {
            link: _response(307, awin),
            awin: _response(302, nonstop),
            nonstop: LinkExtractor.requests.Timeout('read timeout'),
        })
        self.assertEqual(chain, (link, awin, nonstop))
        self.assertEqual(LinkExtractor.match_redirect_chain(chain), (awin, 'awin'))

    def test_failed_first_request_returns_only_the_link(self):
        error = LinkExtractor.requests.ConnectionError('refused')
        chain, _ = self._resolve('https://short.example/a', {'https://short.example/a': error})
        self.assertEqual(chain, ('https://short.example/a',))

    def test_redirect_loop_stops(self):
        a, b = 'https://a.example/', 'https://b.example/'
        chain, mock_get = self._resolve(a, {a: _response(302, b), b: _response(302, a)})
        self.assertEqual(chain, (a, b))
        self.assertEqual(mock_get.call_count, 2)

    def test_redirect_to_app_link_stops(self):
        chain, _ = self._resolve('https://short.example/a',
                                 {'https://short.example/a': _response(302, 'itms-apps://apps.apple.com/app/id1')})
        self.assertEqual(chain, ('https://short.example/a',))

    def test_number_of_redirects_is_limited(self):
        responses = {f'https://r.example/{i}': _response(302, f'https://r.example/{i + 1}') for i in range(50)}
        chain, mock_get = self._resolve('https://r.example/0', responses)
        self.assertEqual(len(chain), LinkExtractor.MAX_REDIRECTS + 1)
        self.assertEqual(mock_get.call_count, LinkExtractor.MAX_REDIRECTS)

    def test_result_is_cached(self):
        chain, mock_get = self._resolve('https://short.example/a', {})
        self.assertEqual(LinkExtractor.resolve_redirects('https://short.example/a'), chain)
        mock_get.assert_called_once()


class TestMatchRedirectChain(unittest.TestCase):

    def test_network_in_intermediate_step(self):
        awin = 'https://www.awin1.com/cread.php?awinmid=52889&awinaffid=393079'
        chain = ('https://blog.example/camperdays', awin, 'https://www.camperdays.de/?nsctrid=v01')
        self.assertEqual(LinkExtractor.match_redirect_chain(chain), (awin, 'awin'))

    def test_first_matching_step_wins(self):
        # The network the publisher used, not the one of a later step
        skim = 'https://go.skimresources.com/?id=1X2&url=https%3A%2F%2Fshop.example'
        awin = 'https://www.awin1.com/cread.php?awinmid=1&awinaffid=2'
        self.assertEqual(LinkExtractor.match_redirect_chain(('https://blog.example/x', skim, awin)),
                         (skim, 'skimlinks'))

    def test_no_matching_step_gives_final_target(self):
        chain = ('https://blog.example/x', 'https://shop.example/', 'https://shop.example/de/')
        self.assertEqual(LinkExtractor.match_redirect_chain(chain), ('https://shop.example/de/', None))

    def test_single_link(self):
        self.assertEqual(LinkExtractor.match_redirect_chain(('https://shop.example/',)),
                         ('https://shop.example/', None))


# ─────────────────────────────────────────────────────────────────────────────
# get_price_comparison_site
# ─────────────────────────────────────────────────────────────────────────────

class TestGetPriceComparisonSite(unittest.TestCase):

    def test_empty_url_returns_none(self):
        self.assertIsNone(get_price_comparison_site(''))
        self.assertIsNone(get_price_comparison_site(None))

    def test_url_without_host_returns_none(self):
        self.assertIsNone(get_price_comparison_site('/relative/path'))

    def test_domain_is_detected(self):
        self.assertEqual(get_price_comparison_site('https://www.idealo.de/preisvergleich/'), 'idealo')

    def test_host_is_case_insensitive(self):
        self.assertEqual(get_price_comparison_site('https://WWW.IDEALO.DE/'), 'idealo')

    def test_subdomain_is_detected(self):
        self.assertEqual(get_price_comparison_site('https://suche.guenstiger.de/x'), 'guenstiger')

    def test_look_alike_domain_is_not_detected(self):
        self.assertIsNone(get_price_comparison_site('https://notidealo.de/'))
        self.assertIsNone(get_price_comparison_site('https://idealo.de.example.com/'))

    def test_regular_site_is_not_detected(self):
        self.assertIsNone(get_price_comparison_site('https://www.wikihow.com/Cut-Frozen-Meat'))


# ─────────────────────────────────────────────────────────────────────────────
# extract_affiliate_links
# ─────────────────────────────────────────────────────────────────────────────

class TestExtractAffiliateLinks(unittest.TestCase):

    def test_page_without_links_returns_empty_list(self):
        links, _ = _extract(_page('<p>No links here.</p>'))
        self.assertEqual(links, [])

    def test_result_contains_link_network_tag_and_location(self):
        links, _ = _extract(_page('<article><p><a href="https://amzn.to/3xyz">Buy</a></p></article>'))
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0]['link'], 'https://amzn.to/3xyz')
        self.assertEqual(links[0]['network'], 'amazon')
        self.assertIn('href="https://amzn.to/3xyz"', links[0]['tag'])
        self.assertEqual(links[0]['location'][:4], ['p', 'article', 'body', 'html'])

    def test_known_network_without_rel_is_detected_without_resolution(self):
        html = _page('<a href="https://troubadour.pxf.io/LX2DOM">Troubadour</a>')
        links, mock_resolve = _extract(html)
        self.assertEqual([link['network'] for link in links], ['impact'])
        mock_resolve.assert_not_called()

    def test_known_network_with_rel_is_detected_without_resolution(self):
        html = _page('<a rel="nofollow" href="https://geni.us/YvNw">Buy from Amazon</a>')
        links, mock_resolve = _extract(html)
        self.assertEqual([link['network'] for link in links], ['geniuslink'])
        mock_resolve.assert_not_called()

    def test_unknown_link_without_rel_is_not_resolved(self):
        html = _page('<a href="https://backpackies.co/ac-daily-plus">Able Carry</a>')
        links, mock_resolve = _extract(
            html, resolved={'https://backpackies.co/ac-daily-plus': 'https://ablecarry.com/?sca_ref=1.a'})
        self.assertEqual(links, [])
        mock_resolve.assert_not_called()

    def test_unknown_link_with_rel_is_resolved_and_detected(self):
        for rel in ('nofollow', 'sponsored', 'nofollow noopener'):
            with self.subTest(rel=rel):
                html = _page(f'<a rel="{rel}" href="https://short.example/abc">Shop</a>')
                links, mock_resolve = _extract(
                    html, resolved={'https://short.example/abc': 'https://www.amazon.de/dp/B0ABC?tag=mysite-21'})
                mock_resolve.assert_called_once_with('https://short.example/abc')
                self.assertEqual(len(links), 1)
                self.assertEqual(links[0]['network'], 'amazon')
                # The resolved target is stored, not the short link
                self.assertEqual(links[0]['link'], 'https://www.amazon.de/dp/B0ABC?tag=mysite-21')

    def test_network_in_intermediate_redirect_step_is_detected(self):
        # e.g. Pretty Links "/camperdays" -> awin1.com/cread.php -> camperdays.de (no parameter left)
        awin = 'https://www.awin1.com/cread.php?awinmid=52889&awinaffid=393079'
        html = _page('<a rel="nofollow" href="https://short.example/camperdays">CamperDays</a>')
        links, _ = _extract(html, resolved={
            'https://short.example/camperdays': [awin, 'https://www.camperdays.de/?nsctrid=v01']})
        # The matching step is stored, not the final target
        self.assertEqual([(x['link'], x['network']) for x in links], [(awin, 'awin')])

    def test_redirect_chain_without_network_stores_final_target(self):
        html = _page('<main><a rel="sponsored" href="https://short.example/a">Shop</a></main>')
        links, _ = _extract(html, resolved={
            'https://short.example/a': ['https://shop.example/', 'https://shop.example/de/']})
        self.assertEqual([(x['link'], x['network']) for x in links],
                         [('https://shop.example/de/', SPONSORED_UNKNOWN)])

    def test_noopener_link_is_not_resolved(self):
        # noopener is a security attribute, e.g. on all internal review links of
        # thegamehaus.com/igaming; following those links found nothing
        for rel in ('noopener', 'noopener noreferrer'):
            with self.subTest(rel=rel):
                html = _page(f'<a rel="{rel}" target="_blank" href="https://short.example/abc">Shop</a>')
                links, mock_resolve = _extract(
                    html, resolved={'https://short.example/abc': 'https://www.amazon.de/dp/B0ABC?tag=mysite-21'})
                mock_resolve.assert_not_called()
                self.assertEqual(links, [])

    def test_noopener_link_of_known_network_is_detected(self):
        html = _page('<a rel="noopener" href="https://www.amazon.de/dp/B0ABC?tag=mysite-21">Amazon</a>')
        links, _ = _extract(html)
        self.assertEqual([link['network'] for link in links], ['amazon'])

    def test_comma_separated_rel_is_resolved_and_detected(self):
        # e.g. stabmixer-test.de: <a rel="nofollow, noindex" href=".../service/...">
        link = 'https://www.stabmixer-test.de/service/braun-multiquick-7-mq-785.html'
        target = 'https://www.amazon.de/gp/product/B00EQB0ZUE/?linkCode=as2&tag=stabmixer1-21'
        for rel in ('nofollow, noindex', 'nofollow,noindex', 'noindex,nofollow'):
            with self.subTest(rel=rel):
                html = _page(f'<a rel="{rel}" href="{link}">Zum besten Angebot auf Amazon.de</a>')
                links, mock_resolve = _extract(html, resolved={link: target})
                mock_resolve.assert_called_once_with(link)
                self.assertEqual([(x['link'], x['network']) for x in links], [(target, 'amazon')])

    def test_rel_is_case_insensitive(self):
        html = _page('<a rel="NoFollow" href="https://short.example/abc">Shop</a>')
        links, _ = _extract(html, resolved={'https://short.example/abc': 'https://amzn.to/3xyz'})
        self.assertEqual([link['network'] for link in links], ['amazon'])

    def test_comma_separated_sponsored_of_unknown_network(self):
        html = _page('<p><a rel="sponsored, noopener" href="https://www.example-shop.com/p/1">Shop</a></p>')
        links, _ = _extract(html)
        self.assertEqual([link['network'] for link in links], [SPONSORED_UNKNOWN])

    def test_rel_without_relevant_value_is_not_resolved(self):
        html = _page('<a rel="noindex, external" href="https://short.example/abc">Shop</a>')
        links, mock_resolve = _extract(html, resolved={'https://short.example/abc': 'https://amzn.to/3xyz'})
        self.assertEqual(links, [])
        mock_resolve.assert_not_called()

    def test_redirect_path_link_without_rel_is_resolved_and_detected(self):
        link = 'https://www.example-blog.com/out/braun-multiquick'
        html = _page(f'<a href="{link}">Unsere Empfehlung</a>')
        links, mock_resolve = _extract(html, resolved={link: 'https://www.amazon.de/dp/B0ABC?tag=mysite-21'})
        mock_resolve.assert_called_once_with(link)
        self.assertEqual([x['network'] for x in links], ['amazon'])

    def test_relative_redirect_path_link_is_resolved(self):
        link = 'https://www.example-blog.com/recommends/product'
        links, mock_resolve = _extract(_page('<a href="/recommends/product">Buy</a>'),
                                       resolved={link: 'https://amzn.to/3xyz'})
        mock_resolve.assert_called_once_with(link)
        self.assertEqual([x['network'] for x in links], ['amazon'])

    def test_redirect_path_link_to_normal_page_is_not_detected(self):
        link = 'https://www.example-blog.com/link/partners'
        links, mock_resolve = _extract(_page(f'<a href="{link}">Partners</a>'),
                                       resolved={link: 'https://www.example-blog.com/partners.html'})
        mock_resolve.assert_called_once_with(link)
        self.assertEqual(links, [])

    def test_plain_internal_link_without_rel_is_not_resolved(self):
        html = _page('<a href="/service/braun-multiquick-7-mq-785.html">Braun</a>'
                     '<a href="/blog/out/product">Blog</a>')
        links, mock_resolve = _extract(html)
        self.assertEqual(links, [])
        mock_resolve.assert_not_called()

    def test_redirect_path_on_other_site_without_rel_is_not_resolved(self):
        links, mock_resolve = _extract(_page('<a href="https://other-site.com/go/product">Other</a>'))
        self.assertEqual(links, [])
        mock_resolve.assert_not_called()

    def test_unresolvable_nofollow_link_is_not_detected(self):
        # resolve_redirects() returns only the original link if the request fails
        links, mock_resolve = _extract(_page('<a rel="nofollow" href="https://short.example/abc">Shop</a>'))
        mock_resolve.assert_called_once()
        self.assertEqual(links, [])

    def test_resolved_link_of_unknown_network_is_not_detected(self):
        html = _page('<a rel="nofollow" href="https://short.example/abc">Shop</a>')
        links, _ = _extract(html, resolved={'https://short.example/abc': 'https://www.example-shop.com/p/1'})
        self.assertEqual(links, [])

    def test_sponsored_link_of_unknown_network_in_content(self):
        html = _page('<main><p><a rel="sponsored" href="https://www.example-shop.com/p/1">Shop</a></p></main>')
        links, _ = _extract(html)
        self.assertEqual([link['network'] for link in links], [SPONSORED_UNKNOWN])

    def test_sponsored_link_of_unknown_network_in_site_wide_area_is_ignored(self):
        for area in ('header', 'nav', 'footer'):
            with self.subTest(area=area):
                html = _page(f'<{area}><div><a rel="sponsored" href="https://partner.example.com/">Partner</a></div></{area}>')
                links, _ = _extract(html)
                self.assertEqual(links, [])

    def test_known_network_in_site_wide_area_is_detected(self):
        links, _ = _extract(_page('<footer><a href="https://amzn.to/3xyz">Amazon</a></footer>'))
        self.assertEqual([link['network'] for link in links], ['amazon'])

    def test_nofollow_link_of_unknown_network_is_not_sponsored_unknown(self):
        links, _ = _extract(_page('<p><a rel="nofollow" href="https://www.example-shop.com/p/1">Shop</a></p>'))
        self.assertEqual(links, [])

    def test_same_link_is_counted_once(self):
        html = _page('<a href="https://amzn.to/3xyz"><img src="x.jpg"></a>'
                     '<a href="https://amzn.to/3xyz">Buy on Amazon</a>')
        links, _ = _extract(html)
        self.assertEqual(len(links), 1)

    def test_different_links_of_same_network_are_counted_separately(self):
        html = _page('<a href="https://amzn.to/1">A</a><a href="https://amzn.to/2">B</a>')
        links, _ = _extract(html)
        self.assertEqual([link['link'] for link in links], ['https://amzn.to/1', 'https://amzn.to/2'])

    def test_short_links_resolving_to_same_target_are_counted_once(self):
        target = 'https://www.amazon.de/dp/B0ABC?tag=mysite-21'
        html = _page('<a rel="nofollow" href="https://short.example/a">A</a>'
                     '<a rel="nofollow" href="https://short.example/b">B</a>')
        links, _ = _extract(html, resolved={'https://short.example/a': target,
                                            'https://short.example/b': target})
        self.assertEqual([link['link'] for link in links], [target])

    def test_other_gl_operations_pages_are_not_detected(self):
        for link in ('https://www.freiepresse.de/erfahrungen/finanzen/kreditkarten/studenten-jugendliche/',
                     'https://www.freiepresse.de/erfahrungen/go/',
                     'https://www.blick.de/vergleich/go/',
                     'https://www.freiepresse.de/go/easybank/creditcard',
                     'https://www.blick.de/vergleich/ionos-alternative/',
                     'https://www.example.com/blog/erfahrungen/go/easybank',
                     'https://www.example.com/?next=/erfahrungen/go/easybank'):
            with self.subTest(link=link):
                self.assertIsNone(get_affiliate_network(link))

    def test_finanztip_links_in_page_and_browser_form(self):
        # The HTML from the server contains "/ext/<linkcode>/"; in the browser a script
        # rewrites it to a protocol-relative tools.finanztip.de tracking link
        html = _page('<a href="/ext/norwegian-kreditkarte-ratgeber-web/" target="_blank" class="affiliate">Zum Angebot *</a>'
                     '<a href="//tools.finanztip.de/track/?linkcode=awa7-kreditkarte-ratgeber-web&amp;type=redir">Awa7</a>')
        links, mock_resolve = _extract(html, page_url='https://www.finanztip.de/kreditkarten/kreditkarte-studenten/')
        mock_resolve.assert_not_called()
        self.assertEqual([(x['link'], x['network']) for x in links], [
            ('https://www.finanztip.de/ext/norwegian-kreditkarte-ratgeber-web/', 'finanztip'),
            ('https://tools.finanztip.de/track/?linkcode=awa7-kreditkarte-ratgeber-web&type=redir', 'finanztip'),
        ])

    def test_relative_link_is_made_absolute_with_page_url(self):
        html = _page('<a href="/d/link/elinker.php?pp=abc&amp;url=lxxtw">264,99 €</a>')
        links, _ = _extract(html, page_url='https://www.testberichte.de/testsieger/x.html')
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0]['network'], 'testberichte')
        self.assertEqual(links[0]['link'], 'https://www.testberichte.de/d/link/elinker.php?pp=abc&url=lxxtw')

    def test_base_href_overrides_page_url(self):
        html = ('<html><head><base href="https://www.testberichte.de/"></head><body>'
                '<a href="d/link/elinker.php?pp=abc">Offer</a></body></html>')
        links, _ = _extract(html, page_url='https://www.example.com/page/')
        self.assertEqual(links[0]['link'], 'https://www.testberichte.de/d/link/elinker.php?pp=abc')

    def test_relative_link_without_page_url_is_skipped(self):
        links, mock_resolve = _extract(_page('<a rel="nofollow" href="/go/amazon">Buy</a>'), page_url=None)
        self.assertEqual(links, [])
        mock_resolve.assert_not_called()

    def test_non_http_links_are_skipped(self):
        html = _page('<a rel="nofollow" href="#top">Top</a>'
                     '<a rel="nofollow" href="javascript:;">Shop</a>'
                     '<a rel="nofollow" href="mailto:info@example.com">Mail</a>'
                     '<a rel="nofollow" href="tel:+49123">Call</a>'
                     '<a rel="nofollow" href="   ">Empty</a>')
        links, mock_resolve = _extract(html)
        self.assertEqual(links, [])
        mock_resolve.assert_not_called()

    def test_link_with_surrounding_whitespace_is_detected(self):
        links, _ = _extract(_page('<a href="  https://amzn.to/3xyz  ">Buy</a>'))
        self.assertEqual([link['link'] for link in links], ['https://amzn.to/3xyz'])

    def test_anchor_without_href_is_ignored(self):
        links, _ = _extract(_page('<a name="section">Section</a>'))
        self.assertEqual(links, [])


# ─────────────────────────────────────────────────────────────────────────────
# get_rel_values / check_rel
# ─────────────────────────────────────────────────────────────────────────────

def _a(attrs: str):
    return BeautifulSoup(f'<a {attrs} href="https://www.example.com/">x</a>', 'html.parser').a


class TestIsRedirectPathLink(unittest.TestCase):

    PAGE = 'https://www.example-blog.com/best-backpacks/'

    def test_configured_paths_on_own_site(self):
        for path in ('out', 'recommends', 'link', 'go'):
            with self.subTest(path=path):
                self.assertTrue(is_redirect_path_link(f'https://www.example-blog.com/{path}/product', self.PAGE))

    def test_path_is_case_insensitive(self):
        self.assertTrue(is_redirect_path_link('https://www.example-blog.com/Go/Product', self.PAGE))

    def test_query_after_redirect_path(self):
        self.assertTrue(is_redirect_path_link('https://www.example-blog.com/out?url=https%3A%2F%2Fshop.example', self.PAGE))

    def test_bare_redirect_path_is_not_a_redirect_link(self):
        self.assertFalse(is_redirect_path_link('https://www.example-blog.com/out/', self.PAGE))
        self.assertFalse(is_redirect_path_link('https://www.example-blog.com/go', self.PAGE))

    def test_www_and_scheme_are_ignored(self):
        self.assertTrue(is_redirect_path_link('http://example-blog.com/go/product', self.PAGE))
        self.assertTrue(is_redirect_path_link('https://www.example-blog.com/go/product',
                                              'https://example-blog.com/'))

    def test_redirect_path_must_be_first_segment(self):
        self.assertFalse(is_redirect_path_link('https://www.example-blog.com/blog/out/product', self.PAGE))

    def test_other_paths_are_not_redirect_links(self):
        for path in ('service/product.html', 'outdoor/backpacks', 'golf/clubs', 'links.html'):
            with self.subTest(path=path):
                self.assertFalse(is_redirect_path_link(f'https://www.example-blog.com/{path}', self.PAGE))

    def test_other_hosts_are_not_redirect_links(self):
        self.assertFalse(is_redirect_path_link('https://other-site.com/go/product', self.PAGE))
        self.assertFalse(is_redirect_path_link('https://shop.example-blog.com/go/product', self.PAGE))
        self.assertFalse(is_redirect_path_link('https://example-blog.com.evil.com/go/product', self.PAGE))

    def test_without_page_url(self):
        self.assertFalse(is_redirect_path_link('https://www.example-blog.com/go/product', None))


class TestRelValues(unittest.TestCase):

    def test_missing_or_empty_rel(self):
        self.assertEqual(get_rel_values(_a('')), set())
        self.assertEqual(get_rel_values(_a('rel=""')), set())
        self.assertFalse(check_rel(_a('')))

    def test_space_separated_values(self):
        self.assertEqual(get_rel_values(_a('rel="nofollow noopener noreferrer"')),
                         {'nofollow', 'noopener', 'noreferrer'})

    def test_comma_separated_values(self):
        for rel in ('nofollow, noindex', 'nofollow,noindex', ' nofollow ,noindex, '):
            with self.subTest(rel=rel):
                self.assertEqual(get_rel_values(_a(f'rel="{rel}"')), {'nofollow', 'noindex'})

    def test_values_are_lower_case(self):
        self.assertEqual(get_rel_values(_a('rel="NoFollow Sponsored"')), {'nofollow', 'sponsored'})

    def test_check_rel(self):
        for rel, expected in [('nofollow', True), ('noopener', False), ('sponsored', True),
                              ('noopener noreferrer', False), ('nofollow noopener', True),
                              ('nofollow, noindex', True), ('noreferrer', False),
                              ('noindex, follow', False), ('index, follow', False)]:
            with self.subTest(rel=rel):
                self.assertEqual(check_rel(_a(f'rel="{rel}"')), expected)


# ─────────────────────────────────────────────────────────────────────────────
# Masked links (document.lm link masking, e.g. freiepresse.de/erfahrungen)
# ─────────────────────────────────────────────────────────────────────────────

_FP_PAGE_URL = 'https://www.freiepresse.de/erfahrungen/finanzen/kreditkarten/studenten-jugendliche/'


def _lm_script(entries, prefix=True):
    """A link masking script in the format of freiepresse.de/erfahrungen."""
    encoded = base64.b64encode(json.dumps(entries).encode('utf-8')).decode('ascii')
    script = 'document.lm = Object.assign({}, document.lm, JSON.parse(window.atob("%s")));' % encoded
    if prefix:
        script = 'document.lm = document.lm || {}; ' + script
    return f'<script>{script}</script>'


# Cut-down version of the provider boxes on freiepresse.de/erfahrungen: the buttons are
# <span data-id> without a link, the targets are only in the base64-encoded document.lm table
_FP_HTML = _page(
    '<div class="provider-bonusbox">'
    '<span class="Ep button pointer o" data-code="nicht benötigt" data-is-exclusive="0" data-id="7">Zum Anbieter</span>'
    '</div>'
    '<div class="provider-bonusbox">'
    '<span class="Ep button pointer o" data-code="nicht benötigt" data-is-exclusive="0" data-id="8">Zum Anbieter</span>'
    '</div>'
    '<div class="provider-bonusbox">'
    '<span class="np c-pointer pointer o" data-id="10">Easybank</span>'
    '</div>'
    '<footer><span class="pointer" data-id="2">LinkedIn</span></footer>'
    '<p><span data-id="99">no entry in the table</span></p>'
    + _lm_script({
        '2': {'href': 'https://www.linkedin.com/in/author/'},
        '7': {'href': '/erfahrungen/go/easybank/creditcard', 'position': 'box'},
        '8': {'href': '/erfahrungen/go/tf-bank/creditcard'},
        '10': {'href': '/erfahrungen/go/easybank/creditcard'},
    })
)


class TestMaskedLinkTable(unittest.TestCase):

    def _table(self, html):
        return get_masked_link_table(BeautifulSoup(html, 'html.parser'))

    def test_page_without_table(self):
        self.assertEqual(self._table(_page('<script>var x = 1;</script>')), {})

    def test_table_is_decoded(self):
        self.assertEqual(self._table(_FP_HTML), {
            '2': 'https://www.linkedin.com/in/author/',
            '7': '/erfahrungen/go/easybank/creditcard',
            '8': '/erfahrungen/go/tf-bank/creditcard',
            '10': '/erfahrungen/go/easybank/creditcard',
        })

    def test_table_without_prefix_statement(self):
        html = _page(_lm_script({'1': {'href': 'https://amzn.to/3xyz'}}, prefix=False))
        self.assertEqual(self._table(html), {'1': 'https://amzn.to/3xyz'})

    def test_several_tables_are_merged(self):
        html = _page(_lm_script({'1': {'href': '/go/a'}}) + _lm_script({'2': {'href': '/go/b'}}))
        self.assertEqual(self._table(html), {'1': '/go/a', '2': '/go/b'})

    def test_entries_without_href_are_ignored(self):
        html = _page(_lm_script({'1': {'position': 'box'}, '2': {'href': ''}, '3': 'text', '4': {'href': '/go/x'}}))
        self.assertEqual(self._table(html), {'4': '/go/x'})

    def test_invalid_tables_are_ignored(self):
        not_json = base64.b64encode(b'not json').decode('ascii')
        not_dict = base64.b64encode(b'[1, 2]').decode('ascii')
        html = _page('<script>document.lm = JSON.parse(window.atob("%s"));</script>'
                     '<script>document.lm = JSON.parse(window.atob("%s"));</script>'
                     '<script>document.lm = JSON.parse(window.atob("a"));</script>' % (not_json, not_dict))
        self.assertEqual(self._table(html), {})

    def test_masked_links_are_spans_with_table_entry(self):
        masked = get_masked_links(BeautifulSoup(_FP_HTML, 'html.parser'))
        self.assertEqual([(span['data-id'], href) for span, href in masked], [
            ('7', '/erfahrungen/go/easybank/creditcard'),
            ('8', '/erfahrungen/go/tf-bank/creditcard'),
            ('10', '/erfahrungen/go/easybank/creditcard'),
            ('2', 'https://www.linkedin.com/in/author/'),
        ])

    def test_spans_without_table_are_not_masked_links(self):
        self.assertEqual(get_masked_links(BeautifulSoup(_page('<span data-id="7">x</span>'), 'html.parser')), [])


class TestExtractMaskedLinks(unittest.TestCase):

    def test_masked_affiliate_links_are_detected_without_resolution(self):
        links, mock_resolve = _extract(_FP_HTML, page_url=_FP_PAGE_URL)
        mock_resolve.assert_not_called()
        # The easybank target is used by two buttons and is counted once
        self.assertEqual([(x['link'], x['network']) for x in links], [
            ('https://www.freiepresse.de/erfahrungen/go/easybank/creditcard', 'gl_operations'),
            ('https://www.freiepresse.de/erfahrungen/go/tf-bank/creditcard', 'gl_operations'),
        ])
        self.assertTrue(links[0]['tag'].startswith('<span'))
        self.assertIn('div', links[0]['location'])

    def test_masked_link_to_known_network(self):
        html = _page('<span data-id="1">Bei Amazon</span>' + _lm_script({'1': {'href': 'https://amzn.to/3xyz'}}))
        links, _ = _extract(html, page_url=_FP_PAGE_URL)
        self.assertEqual([x['network'] for x in links], ['amazon'])

    def test_masked_link_to_own_site_is_resolved(self):
        html = _page('<span data-id="1">Zum Anbieter</span>'
                     + _lm_script({'1': {'href': '/erfahrungen/trading/etoro/aktionscode/'}}))
        target = 'https://www.freiepresse.de/erfahrungen/trading/etoro/aktionscode/'
        links, mock_resolve = _extract(html, page_url=_FP_PAGE_URL,
                                       resolved={target: 'https://www.awin1.com/cread.php?awinmid=1&awinaffid=2'})
        mock_resolve.assert_called_once_with(target)
        self.assertEqual([x['network'] for x in links], ['awin'])

    def test_masked_link_to_other_site_is_not_resolved(self):
        html = _page('<span data-id="1">Profil</span>'
                     + _lm_script({'1': {'href': 'https://www.linkedin.com/in/author/'}}))
        links, mock_resolve = _extract(html, page_url=_FP_PAGE_URL)
        self.assertEqual(links, [])
        mock_resolve.assert_not_called()

    def test_masked_relative_link_without_page_url_is_skipped(self):
        links, mock_resolve = _extract(_FP_HTML, page_url=None)
        self.assertEqual(links, [])
        mock_resolve.assert_not_called()


    def test_gl_operations_key_is_in_config(self):
        self.assertIn(GL_OPERATIONS, {n['key'] for n in LinkExtractor.AFFILIATE_NETWORKS})

    def test_masked_go_links_in_any_section_are_detected_without_resolution(self):
        # thegamehaus.com/igaming uses the same link masking, with the section "/igaming/"
        html = _page('<div class="toplist">'
                     '<span class="button pointer" data-id="1">Play now</span>'
                     '<span class="button pointer" data-id="2">Bet now</span>'
                     '<span class="pointer" data-id="3">Read review</span>'
                     '</div>'
                     + _lm_script({'1': {'href': '/igaming/go/bc-game/casino/3394'},
                                   '2': {'href': '/igaming/go/bet365/sport'},
                                   '3': {'href': '/igaming/reviews/bet365/'}}))
        page_url = 'https://thegamehaus.com/igaming/'
        links, mock_resolve = _extract(html, page_url=page_url)
        self.assertEqual([(x['link'], x['network']) for x in links], [
            ('https://thegamehaus.com/igaming/go/bc-game/casino/3394', GL_OPERATIONS),
            ('https://thegamehaus.com/igaming/go/bet365/sport', GL_OPERATIONS),
        ])
        # Only the masked link to the review page is followed
        mock_resolve.assert_called_once_with('https://thegamehaus.com/igaming/reviews/bet365/')

    def test_unmasked_go_link_in_other_section_is_not_detected(self):
        # Without link masking, "/igaming/go/..." is not recognised by its path alone
        html = _page('<a href="/igaming/go/bet365/sport">bet365</a>')
        links, mock_resolve = _extract(html, page_url='https://thegamehaus.com/igaming/')
        self.assertEqual(links, [])
        mock_resolve.assert_not_called()


class TestIsMaskedRedirectLink(unittest.TestCase):

    _PAGE = 'https://thegamehaus.com/igaming/'

    def test_go_links_to_own_site(self):
        for link in ('https://thegamehaus.com/igaming/go/bet365/sport',
                     'https://www.thegamehaus.com/igaming/go/bet365',
                     'https://thegamehaus.com/go/bet365',
                     'https://thegamehaus.com/igaming/GO/bet365/'):
            with self.subTest(link=link):
                self.assertTrue(is_masked_redirect_link(link, self._PAGE))

    def test_other_links(self):
        for link in ('https://thegamehaus.com/igaming/go/',
                     'https://thegamehaus.com/igaming/reviews/bet365/',
                     'https://thegamehaus.com/igaming/goal/bet365',
                     'https://thegamehaus.com/igaming/?next=/go/bet365',
                     'https://other-site.com/igaming/go/bet365/sport'):
            with self.subTest(link=link):
                self.assertFalse(is_masked_redirect_link(link, self._PAGE))

    def test_without_page_url(self):
        self.assertFalse(is_masked_redirect_link('https://thegamehaus.com/go/bet365', None))


class TestIsSameSite(unittest.TestCase):

    def test_same_host_ignoring_www_and_scheme(self):
        self.assertTrue(is_same_site('http://freiepresse.de/x', _FP_PAGE_URL))
        self.assertTrue(is_same_site('https://www.freiepresse.de/x', 'https://freiepresse.de/'))

    def test_other_hosts(self):
        self.assertFalse(is_same_site('https://abo.freiepresse.de/', _FP_PAGE_URL))
        self.assertFalse(is_same_site('https://www.linkedin.com/', _FP_PAGE_URL))
        self.assertFalse(is_same_site('https://www.freiepresse.de/x', None))


# ─────────────────────────────────────────────────────────────────────────────
# getTextLength
# ─────────────────────────────────────────────────────────────────────────────

class TestGetTextLength(unittest.TestCase):

    def test_counts_text_without_markup(self):
        self.assertEqual(getTextLength('<p>Hello <b>World</b></p>'), len('Hello World'))

    def test_empty_html_has_length_zero(self):
        self.assertEqual(getTextLength(''), 0)


# ─────────────────────────────────────────────────────────────────────────────
# AffiliateLinks classifier
# ─────────────────────────────────────────────────────────────────────────────

class TestAffiliateLinksClassifier(unittest.TestCase):

    def setUp(self):
        self.classifier = AffiliateLinks()
        self.helper = MagicMock()

    def _indicators(self, html, **result):
        self.helper.decode_code.return_value = html
        result.setdefault('file_path', 'abc.zip')
        with patch.object(LinkExtractor, 'resolve_redirects', side_effect=lambda link: (link,)):
            return self.classifier.get_indicators(result, self.helper)

    def test_indicators_for_page_with_affiliate_links(self):
        html = _page('<a href="https://amzn.to/1">A</a><a href="https://amzn.to/2">B</a>'
                     '<a href="https://www.awin1.com/cread.php?awinmid=1&amp;awinaffid=2">C</a>')
        indicators = self._indicators(html, url='https://www.example-blog.com/')
        self.helper.decode_code.assert_called_once_with('abc.zip')
        self.assertEqual(indicators['affiliate_links_count'], 3)
        self.assertEqual(indicators['affiliate_links'][0], 'https://amzn.to/1')
        self.assertEqual(indicators['affiliate_links_per_network'], {'aff_link_amazon': 2, 'aff_link_awin': 1})
        self.assertEqual(indicators['text_length'], getTextLength(html))
        self.assertFalse(indicators['price_comparison_site'])

    def test_indicators_for_page_without_affiliate_links(self):
        indicators = self._indicators(_page('<a href="https://www.example.com/">Home</a>'),
                                      url='https://www.example-blog.com/')
        self.assertEqual(indicators['affiliate_links_count'], 0)
        self.assertEqual(indicators['affiliate_links'], [])
        self.assertEqual(indicators['affiliate_links_per_network'], {})

    def test_final_url_is_used_for_relative_links_and_price_comparison(self):
        html = _page('<a href="/modules/cms/redirect.php?mc=1234&amp;pid=5678">Offer</a>')
        indicators = self._indicators(html, url='https://short.example/x',
                                      final_url='https://www.billiger.de/produkt/1')
        self.assertEqual(indicators['affiliate_links'],
                         ['https://www.billiger.de/modules/cms/redirect.php?mc=1234&pid=5678'])
        self.assertTrue(indicators['price_comparison_site'])

    def test_url_is_used_without_final_url(self):
        indicators = self._indicators(_page('<p>Text</p>'), url='https://www.idealo.de/x', final_url=None)
        self.assertTrue(indicators['price_comparison_site'])

    def test_no_html_returns_empty_indicators(self):
        self.assertEqual(self._indicators('', url='https://www.example.com/'), {})

    def test_missing_file_path_returns_empty_indicators(self):
        indicators = self.classifier.get_indicators({'url': 'https://www.example.com/'}, self.helper)
        self.assertEqual(indicators, {})
        self.helper.decode_code.assert_not_called()

    def test_process_result_returns_count(self):
        self.assertEqual(self.classifier.process_result({'id': 1}, {'affiliate_links_count': 4}), 4)
        self.assertEqual(self.classifier.process_result({'id': 1}, {'affiliate_links_count': 0}), 0)

    def test_process_result_without_indicators_returns_error(self):
        self.assertEqual(self.classifier.process_result({'id': 1}, {}), 'error')
        self.assertEqual(self.classifier.process_result({'id': 1}, None), 'error')


if __name__ == '__main__':
    unittest.main()
