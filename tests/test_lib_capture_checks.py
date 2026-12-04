"""
Unit tests for rat-backend/sources/libs/lib_capture_checks.py and how the scraper uses them (local test 2026-11-27,
study 30: 3 of 43 screenshots were white and counted as complete, one page was saved only one screen high, the same
URL was saved 4 times, and anti-bot pages were tried 3 times).
"""
import importlib.util
import io
import os
import re
import shutil
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location(
    'lib_capture_checks', os.path.join(ROOT, 'rat-backend', 'sources', 'libs', 'lib_capture_checks.py'))
checks = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(checks)


def _real_pil():
    """The real Pillow, also when another test registered a stub under "PIL" (restored afterwards)."""
    saved = {k: v for k, v in sys.modules.items() if k == 'PIL' or k.startswith('PIL.')}
    for k in saved:
        del sys.modules[k]
    try:
        from PIL import Image, ImageDraw
        return Image, ImageDraw, saved
    except ImportError:
        sys.modules.update(saved)
        raise


class TestBlankScreenshot(unittest.TestCase):
    def setUp(self):
        self.Image, self.ImageDraw, self._saved = _real_pil()

    def tearDown(self):
        for k in [k for k in sys.modules if k == 'PIL' or k.startswith('PIL.')]:
            del sys.modules[k]
        sys.modules.update(self._saved)

    def _jpeg(self, colour='white', text=None, size=(1280, 805)):
        img = self.Image.new('RGB', size, colour)
        if text:
            draw = self.ImageDraw.Draw(img)
            for i in range(20):
                draw.text((40, 30 + i * 30), text, fill='black')
        out = io.BytesIO()
        img.save(out, format='JPEG', quality=90)
        return out.getvalue()

    def test_plain_white_and_plain_colour_are_blank(self):
        self.assertTrue(checks.is_blank_screenshot(self._jpeg('white')))
        self.assertTrue(checks.is_blank_screenshot(self._jpeg((240, 240, 240), size=(1280, 9920))))

    def test_a_page_with_text_is_not_blank(self):
        self.assertFalse(checks.is_blank_screenshot(self._jpeg('white', text='Kaffee und Espresso online kaufen')))

    def test_a_page_with_a_picture_is_not_blank(self):
        img = self.Image.new('RGB', (1280, 805), 'white')
        self.ImageDraw.Draw(img).rectangle((200, 100, 900, 600), fill=(30, 90, 160))
        out = io.BytesIO()
        img.save(out, format='JPEG')
        self.assertFalse(checks.is_blank_screenshot(out.getvalue()))

    def test_no_image_is_not_blank(self):
        for value in (None, b'', 'error', b'%PDF-1.4 ...'):
            self.assertFalse(checks.is_blank_screenshot(value))


class TestInnerScrollScript(unittest.TestCase):
    def test_opens_only_large_scroll_areas(self):
        script = checks.INNER_SCROLL_SCRIPT
        self.assertIn("/(auto|scroll)/.test(st.overflowY)", script)
        self.assertIn('el.clientHeight < vh * 0.5', script)       # small boxes (menus, chat) stay as they are
        self.assertIn("'overflow', 'visible'", script)
        self.assertIn('[document.body, ...document.querySelectorAll', script)   # the body as scroll area (reolink)


class TestCookieBannerRules(unittest.TestCase):
    """Local tests 2026-12-04. Study 29: 25 pages were saved without a screenshot ("blank"): <html> or <body> had a
    class like "cookies" (Modernizr, pokemon.com), "cookie-banner-visible" (fandom.com), "ccm-blocked"
    (roastmarket.de), "show--consent" or "fe-page-consent-manager", and the cookie rules hid the whole page. Review:
    the clicker searched the whole page ("ok" also in "Facebook"), banners were hidden before "accept" could be
    clicked, and plain names like "cookie" also hide content (a recipe card)."""

    def test_vendor_banners_by_name_plain_words_only_as_overlays(self):
        exact = [s.strip() for s in checks.COOKIE_BANNER_SELECTORS.split(',')]
        parts = [s.strip() for s in checks.COOKIE_BANNER_PATTERNS.split(',')]
        self.assertIn('#onetrust-consent-sdk', exact)
        self.assertIn('#usercentrics-root', exact)
        for plain in ('.cookies', '.cookie', '.privacy', '.consent', '[class*="cookie" i]', '[class*="ccm-"]'):
            self.assertIn(plain, parts)
            self.assertNotIn(plain, exact)
        self.assertFalse(set(exact) & set(parts))

    def test_script_never_hides_the_page_and_checks_overlays(self):
        script = checks.COOKIE_BANNER_SCRIPT
        self.assertNotIn('__EXACT__', script)
        self.assertIn(':not(html):not(body)', script)
        self.assertIn("const NOT_CONTENT = 'main, article, [role=\"main\"], h1';", script)
        self.assertIn("st.position === 'fixed' || st.position === 'sticky'", script)
        self.assertIn('[data-rat-banner]', script)

    def test_accept_is_clicked_inside_banners_before_they_are_hidden(self):
        script = checks.COOKIE_BANNER_SCRIPT
        self.assertIn('for (const b of banners()) { if (clickIn(b)) return true; }', script)
        self.assertLess(script.index('clicked = clickAccept()'), script.index('try { hide(); }'))
        accept = script[script.index('const ACCEPT'):script.index('const NEGATIVE')]
        self.assertIn('(^|[^\\p{L}])', accept)                 # whole words: "ok" is not found in "Facebook"
        self.assertNotIn('|consent|', accept)
        negative = script[script.index('const NEGATIVE'):script.index('const CLICKABLE')]
        for word in ('reject', 'ablehnen', 'settings', 'necessary', 'speichern'):
            self.assertIn(word, negative)

    def test_accept_words_are_whole_words(self):
        script = checks.COOKIE_BANNER_SCRIPT
        accept = script[script.index('const ACCEPT = /') + len('const ACCEPT = /'):script.index('/iu;')]
        pattern = re.compile(accept.replace('\\p{L}', 'A-Za-zÀ-ÿĀ-ž'), re.I)
        for text in ('Alle akzeptieren', 'OK', 'Accept all', 'Got it!', 'Zgadzam się'):
            self.assertTrue(pattern.search(text), text)
        for text in ('Facebook', 'Kochbuch', 'Booking', 'Bookmark'):
            self.assertFalse(pattern.search(text), text)

    def test_the_extension_uses_the_same_script(self):
        # recaptured pages must look like the pages RAT saved itself
        ext = os.path.join(ROOT, 'rat-extension', 'lib', 'cookie-banner.js')
        with open(ext, encoding='utf-8') as f:
            self.assertEqual(f.read(), checks.COOKIE_BANNER_SCRIPT)

    def test_script_is_valid_javascript(self):
        node = shutil.which('node')
        if not node:
            return                                               # checked where Node.js is installed (CI has it)
        import tempfile
        with tempfile.NamedTemporaryFile('w', suffix='.js', delete=False, encoding='utf-8') as f:
            f.write(checks.COOKIE_BANNER_SCRIPT)
        try:
            self.assertEqual(subprocess.run([node, '--check', f.name], capture_output=True).returncode, 0)
        finally:
            os.unlink(f.name)

    def test_the_scraper_runs_the_script_and_waits_for_it(self):
        src = open(os.path.join(ROOT, 'rat-backend', 'sources', 'libs', 'lib_sources.py'), encoding='utf-8').read()
        part = src[src.index('def bypass_cookie_banners'):src.index('def take_screenshot')]
        self.assertIn('driver.execute_script(COOKIE_BANNER_SCRIPT)', part)
        self.assertIn('return window.__ratCookieDone === true', part)
        self.assertNotIn('rules.json', src)                       # its network rules were never used
        self.assertNotIn('Network.setBlockedURLs', src)           # set after the page had loaded: no effect
        self.assertFalse(os.path.exists(os.path.join(ROOT, 'rat-backend', 'config', 'rules.json')))

    def test_scroll_lock_is_lifted_only_where_the_page_locks_it(self):
        src = open(os.path.join(ROOT, 'rat-backend', 'sources', 'libs', 'lib_sources.py'), encoding='utf-8').read()
        part = src[src.index('def take_screenshot'):]
        self.assertIn('if (!locked) return;', part)
        self.assertIn("if (locked) de.classList.add('rat-scroll-unlocked');", checks.COOKIE_BANNER_SCRIPT)
        self.assertNotIn('margin: 0 !important', checks.COOKIE_BANNER_SCRIPT)


class TestBrowserErrorPage(unittest.TestCase):
    """Local test 2026-12-04: Chrome's "No internet" page (DNS_PROBE_FINISHED_NO_INTERNET, the dinosaur game) was
    saved as a complete capture of heise.de and idealo.de; Chrome shows it with status 200."""

    def test_chrome_error_page(self):
        html = ('<html><body class="neterror" id="t"><div id="main-frame-error" class="interstitial-wrapper">'
                '<div class="error-code" jscontent="errorCode">DNS_PROBE_FINISHED_NXDOMAIN</div></div></body></html>')
        self.assertEqual(checks.browser_error_page(html), 'DNS_PROBE_FINISHED_NXDOMAIN')
        self.assertEqual(checks.browser_error_page('<html></html>', 'chrome-error://chromewebdata/'), 'browser error page')

    def test_normal_pages(self):
        self.assertIsNone(checks.browser_error_page('<html><body><h1>Error codes like ERR_X explained</h1></body></html>'))
        self.assertIsNone(checks.browser_error_page(None))
        self.assertIsNone(checks.browser_error_page('', 'https://example.org/'))


class TestUsedByTheScraper(unittest.TestCase):
    def _read(self, *parts):
        return open(os.path.join(ROOT, 'rat-backend', *parts), encoding='utf-8').read()

    def test_take_screenshot_retakes_a_blank_picture_and_opens_scroll_areas(self):
        src = self._read('sources', 'libs', 'lib_sources.py')
        self.assertIn('from libs.lib_capture_checks import COOKIE_BANNER_SCRIPT, INNER_SCROLL_SCRIPT, '
                      'browser_error_page, is_blank_screenshot', src)
        self.assertIn('driver.execute_script(INNER_SCROLL_SCRIPT)', src)
        self.assertIn('if is_blank_screenshot(png):', src)
        self.assertIn('"Blank screenshot (the page was not drawn); HTML kept, screenshot dropped; "', src)
        self.assertIn('status = "partial" if (blank or no_shot) else "complete"', src)

    def test_backend_chrome_is_muted_without_autoplay(self):
        src = self._read('sources', 'libs', 'lib_sources.py')
        self.assertIn('"chromium_arg": f"--mute-audio,--autoplay-policy=user-gesture-required,"', src)

    def test_the_log_names_the_device(self):
        # local test 2026-12-04: the log did not say whether the phone or the desktop version of a page was saved
        src = self._read('sources', 'libs', 'lib_sources.py')
        self.assertIn('rat_log.info(f"Direct connection (no proxy) for scraping {url} ({shown_as})")', src)
        self.assertIn("shown_as = 'phone' if capture_device(device) == 'mobile' else 'desktop'", src)
        self.assertIn('rat_log.info(f"Desktop screenshot: window set to {target_w}x900")', src)
        self.assertIn('rat_log.info(f"Phone screenshot: {target_w} px wide (emulated phone screen)")', src)
        scraper = self._read('sources', 'sources_scraper.py')
        self.assertIn('''log_msg = (f"Progress set to {progress} for {url} ({'phone' if device == 'mobile' else 'desktop'}): "''',
                      scraper)

    def test_every_browser_gets_its_own_debugging_port(self):
        # local test 2026-12-04: a second scraper took port 9222 while the first Chrome was busy and steered it,
        # so apple.com was saved with the pokemon.com page; the classifiers' Chrome (robots.txt) could do the same
        src = self._read('sources', 'libs', 'lib_sources.py')
        self.assertIn('f"--remote-debugging-port={free_debug_port()}"', src)
        for parts in (('classifier', 'classifiers', 'seo_score', 'libs', 'indicators.py'),
                      ('classifier', 'classifiers', 'geo_score', 'libs', 'indicators.py'),
                      ('classifier', 'classifiers', 'geo_score', 'libs', 'geo_indicators.py')):
            self.assertIn('chromium_arg=f"--remote-debugging-port={_free_debug_port()}"', self._read(*parts), parts)

    def test_lost_window_during_the_screenshot_is_a_warning(self):
        # Chrome losing its window is handled by loading the page once more (3 of 67 pages in a local test, all
        # saved): no red ERROR for it, the exception goes on to that retry
        src = self._read('sources', 'libs', 'lib_sources.py')
        self.assertIn('rat_log.warning("Browser window lost while taking the screenshot; the page is loaded once more")', src)
        part = src[src.index('def take_screenshot'):src.index('def _evaluate_content_quality')]
        handler = part[part.index('if is_lost_window_error(e) or'):]
        self.assertLess(handler.index('raise'), handler.index('rat_log.error(f"Error in take_screenshot'))

    def test_long_pages_get_their_screenshot(self):
        # en.wikipedia.org/wiki/Friedrich_Merz failed 3 times: "Screenshot timeout after 45.00s" (fixed 10 s wait
        # after resizing, 45 s budget); without a screenshot the page was dropped although its HTML was there
        src = self._read('sources', 'libs', 'lib_sources.py')
        self.assertIn('MAX_SCREENSHOT_TIME = min(90, timeout * 0.25)', src)
        self.assertIn('while waited < 10 and stable < 2:', src)
        self.assertIn('"HTML kept without a screenshot; "', src)
        self.assertNotIn('error_codes += f"Screenshot timeout after', src)   # "timeout" made the scraper fail the page
        self.assertIn('status = "partial" if (blank or no_shot) else "complete"', src)

    def test_addresses_without_a_real_host_fail_at_once(self):
        # "https://null/" (a missing link written as text) made DNS errors on every attempt
        src = self._read('sources', 'sources_scraper.py')
        self.assertIn("if not safe_url.startswith(('http://', 'https://')) or '.' not in _host:", src)

    def test_block_pages_are_given_up_at_once(self):
        src = self._read('sources', 'sources_scraper.py')
        self.assertIn("if progress == -1 and result_dict.get('blocked'):", src)
        self.assertIn('counter = 3', src)
        self.assertIn('elif progress == -1 and status_code in (404, 410):', src)   # a missing page stays missing

    def test_browser_error_pages_are_not_archived(self):
        src = self._read('sources', 'libs', 'lib_sources.py')
        self.assertIn('browser_error = None if blocked else browser_error_page(', src)
        self.assertIn('error_codes += f"Website not reached ({browser_error}); browser error page not archived; "', src)

    def test_same_url_without_country_is_saved_once(self):
        src = self._read('sources', 'libs', 'lib_db.py')
        self.assertIn('country IS NOT DISTINCT FROM %s', src)
        self.assertNotIn('and country=%s', src)


if __name__ == '__main__':
    unittest.main()
