"""
Capturing pages despite anti-bot measures (rat-backend/sources), without ever solving challenges:
- anti-bot challenge / block pages are recognised and not archived as the website
- if the browser fails, a plain HTTP request is tried: HTML only, capture status 'partial'
- the scraper's failure rule treats a block page as failed and a working HTTP fallback as success
"""
import ast
import os
import re
import sys
import unittest
from unittest.mock import MagicMock, patch

from bs4 import BeautifulSoup

_BACKEND = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'rat-backend')
_LIB = os.path.join(_BACKEND, 'sources', 'libs', 'lib_sources.py')
_SCRAPER = os.path.join(_BACKEND, 'sources', 'sources_scraper.py')
if _BACKEND not in sys.path:
    sys.path.insert(0, _BACKEND)
from rat_net import mask_credentials  # noqa: E402


def _definitions(path, names, namespace, cls=None):
    """Execute the named top-level definitions (or methods of class ``cls``) of a source file."""
    source = open(path, encoding='utf-8').read()
    body = ast.parse(source).body
    if cls:
        body = next(n for n in body if isinstance(n, ast.ClassDef) and n.name == cls).body
    parts = []
    for node in body:
        name = getattr(node, 'name', None)
        if isinstance(node, ast.Assign):
            name = getattr(node.targets[0], 'id', None)
        if name in names:
            segment = ast.get_source_segment(source, node)
            if cls:   # dedent methods
                segment = '\n'.join(line[4:] if line.startswith('    ') else line for line in segment.splitlines())
            parts.append(segment)
    exec('\n\n'.join(parts), namespace)
    return namespace


NS = _definitions(_LIB, {'STRONG_BLOCK_MARKERS', 'WEAK_BLOCK_MARKERS', 'BLOCK_PAGE_PHRASES', 'detect_block_page',
                        'HTTP_FALLBACK_HEADERS',
                        'MOBILE_DEVICE', 'mobile_user_agent', 'capture_device', 'http_headers'},
                  {'BeautifulSoup': BeautifulSoup, 're': re})
detect = NS['detect_block_page']

CLOUDFLARE = """<!DOCTYPE html><html><head><title>Just a moment...</title></head><body>
<div id="challenge-body-text">Verify you are human by completing the action below.</div>
<script>window._cf_chl_opt={cvId:'3'};</script><script src="/cdn-cgi/challenge-platform/h/b/orchestrate/jsch/v1"></script>
</body></html>"""
ARTICLE = "<html><head><title>Kaffee</title></head><body><main>" + "<p>Kaffee ist ein Getränk. </p>" * 400 + \
          "<script src='https://www.google.com/recaptcha/api.js'></script></main></body></html>"


class TestDetectBlockPage(unittest.TestCase):
    def test_challenge_pages(self):
        self.assertEqual(detect(CLOUDFLARE, 200), 'cloudflare')
        self.assertEqual(detect('<html><body><div id="px-captcha"></div>Press & Hold</body></html>', 403), 'perimeterx')
        self.assertEqual(detect('<html><body><iframe src="https://geo.captcha-delivery.com/x"></iframe></body></html>'), 'datadome')
        self.assertEqual(detect('<html><body>Request unsuccessful. Incapsula incident ID: 123</body></html>'), 'imperva')
        self.assertEqual(detect('<html><body><h1>Access Denied</h1>You don\'t have permission.</body></html>', 403), 'challenge page')
        self.assertEqual(detect('<html><body>Too many requests</body></html>', 429), 'http 429')

    def test_normal_pages_are_not_blocked(self):
        self.assertIsNone(detect(ARTICLE, 200))                      # a long page with a captcha script is a page
        self.assertIsNone(detect('<html><body><p>Kontakt</p><p>Telefon 040 123</p></body></html>', 200))
        self.assertIsNone(detect('', 200))
        self.assertIsNone(detect(None, 200))


class TestHttpFallback(unittest.TestCase):
    def setUp(self):
        self.ns = _definitions(_LIB, {'fetch_http_fallback'},
                               {'requests': MagicMock(), 'detect_block_page': detect, 'rat_log': MagicMock(),
                                'mask_credentials': mask_credentials,
                                'HTTP_FALLBACK_HEADERS': NS['HTTP_FALLBACK_HEADERS'],
                                'http_headers': NS['http_headers']}, cls='Sources')
        self.sources = MagicMock()
        self.sources._evaluate_content_quality.return_value = (1, 'ok')
        self.sources.upload_to_storage.return_value = 'abc.zip'
        self.sources.get_result_meta.return_value = {'ip': '1.2.3.4', 'main': 'example.org'}

    def _response(self, status=200, ctype='text/html; charset=utf-8', text=ARTICLE, url='https://example.org/a'):
        r = MagicMock(status_code=status, text=text, url=url)
        r.headers = {'Content-Type': ctype}
        self.ns['requests'].get.return_value = r

    def test_html_page_is_a_partial_capture(self):
        self._response()
        result = self.ns['fetch_http_fallback'](self.sources, 'https://example.org/a', 'user:pw@10.0.0.1:3128')
        self.assertEqual(result['capture'], {'method': 'http', 'status': 'partial'})
        self.assertEqual(result['file_path'], 'abc.zip')
        self.assertEqual(result['request'], {'status_code': 200, 'content_type': 'text/html'})
        self.sources.upload_to_storage.assert_called_once_with(ARTICLE, None, 'text/html')   # HTML only
        proxies = self.ns['requests'].get.call_args.kwargs['proxies']
        self.assertEqual(proxies['https'], 'http://user:pw@10.0.0.1:3128')

    def test_nothing_usable_gives_none(self):
        for kwargs in ({'status': 403}, {'ctype': 'application/pdf'}, {'text': CLOUDFLARE}):
            self._response(**kwargs)
            self.assertIsNone(self.ns['fetch_http_fallback'](self.sources, 'https://example.org/a'))
        self.sources.upload_to_storage.assert_not_called()

    def test_network_error_gives_none(self):
        self.ns['requests'].get.side_effect = OSError('proxy http://u:p@h:1 refused')
        self.assertIsNone(self.ns['fetch_http_fallback'](self.sources, 'https://example.org/a'))
        self.assertNotIn('u:p@', str(self.ns['rat_log'].info.call_args))


class TestFailureRule(unittest.TestCase):
    capture_failed = staticmethod(_definitions(_SCRAPER, {'capture_failed'}, {})['capture_failed'])

    def test_rule(self):
        ok = {'request': {'status_code': 200, 'content_type': 'text/html'}, 'file_path': 'a.zip'}
        self.assertFalse(self.capture_failed(ok))
        self.assertTrue(self.capture_failed({**ok, 'blocked': 'cloudflare'}))
        self.assertTrue(self.capture_failed({**ok, 'file_path': None}))
        self.assertTrue(self.capture_failed({**ok, 'request': {'status_code': 200, 'content_type': 'error'}}))

    def test_scraper_wiring(self):
        source = open(_SCRAPER, encoding='utf-8').read()
        self.assertIn('run_with_timeout(self.sources.fetch_http_fallback', source)
        self.assertIn("bool(result_dict.get('blocked')) or", source)                 # block page = failed
        self.assertIn("self.db.update_source_capture(source_id", source)
        self.assertIn("get('method') == 'http'", source)                             # fallback not failed by
        lib = open(_LIB, encoding='utf-8').read()                                     # the browser's timeout text
        self.assertIn('blocked = detect_block_page(', lib)
        self.assertIn('page not archived', lib)


if __name__ == '__main__':
    unittest.main()
