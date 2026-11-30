"""
Unit tests for rat-backend/sources/libs/lib_capture_checks.py and how the scraper uses them (local test 2026-11-27,
study 30: 3 of 43 screenshots were white and counted as complete, one page was saved only one screen high, the same
URL was saved 4 times, and anti-bot pages were tried 3 times).
"""
import importlib.util
import io
import os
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


class TestUsedByTheScraper(unittest.TestCase):
    def _read(self, *parts):
        return open(os.path.join(ROOT, 'rat-backend', *parts), encoding='utf-8').read()

    def test_take_screenshot_retakes_a_blank_picture_and_opens_scroll_areas(self):
        src = self._read('sources', 'libs', 'lib_sources.py')
        self.assertIn('from libs.lib_capture_checks import INNER_SCROLL_SCRIPT, is_blank_screenshot', src)
        self.assertIn('driver.execute_script(INNER_SCROLL_SCRIPT)', src)
        self.assertIn('if is_blank_screenshot(png):', src)
        self.assertIn('"Blank screenshot (the page was not drawn); HTML kept, screenshot dropped; "', src)
        self.assertIn('status = "partial" if (blank or no_shot) else "complete"', src)

    def test_backend_chrome_is_muted_without_autoplay(self):
        src = self._read('sources', 'libs', 'lib_sources.py')
        self.assertIn('"chromium_arg": "--mute-audio,--autoplay-policy=user-gesture-required"', src)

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

    def test_same_url_without_country_is_saved_once(self):
        src = self._read('sources', 'libs', 'lib_db.py')
        self.assertIn('country IS NOT DISTINCT FROM %s', src)
        self.assertNotIn('and country=%s', src)


if __name__ == '__main__':
    unittest.main()
