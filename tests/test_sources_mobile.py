"""
Phone captures of result pages (rat-backend/sources):
- results of phone searches (result.device 'mobile'): the backend loads the page as a phone
- every page is saved once, in the version of the device of the search (result.device, since 0023_page_device):
  no second capture
- captures are reused only for the same device
- the browser looks like a phone before the first page is loaded (screen, touch, user agent, client hints)
"""
import os
import unittest
from unittest.mock import MagicMock, patch

from test_sources_capture import NS, _LIB, _definitions
from test_sources_scraper import _GOOD_RESULT, _URL, _make_db, _run

from test_sources_hardening import DB

BAD_RESULT = dict(_GOOD_RESULT, request={'content_type': 'error', 'status_code': 500}, file_path=None)


def devices(sources):
    return [c.kwargs.get('device') for c in sources.save_code.call_args_list]


class TestScraperDevice(unittest.TestCase):
    def test_desktop_study_as_before(self):
        db, _, sources = _run(get_sources=[(1, _URL, None, 'DE', 'desktop')])
        self.assertEqual(devices(sources), ['desktop'])
        db.get_source_check.assert_called_once_with(_URL, None, 'desktop', not_before=db.get_upload_time.return_value,
                                                    screenshot=True)
        db.set_source_mobile.assert_not_called()

    def test_old_rows_without_device_are_desktop(self):
        db, _, sources = _run()                                        # (id, url, country, code)
        self.assertEqual(devices(sources), ['desktop'])

    def test_phone_study_captures_as_a_phone(self):
        db = _make_db()
        db.insert_source.return_value = (5,)
        db.get_result_source_source.return_value = None              # new source row
        db, _, sources = _run(get_sources=[(1, _URL, None, 'DE', 'mobile')], db=db)
        self.assertEqual(devices(sources), ['mobile'])
        db.get_source_check.assert_called_once_with(_URL, None, 'mobile', not_before=db.get_upload_time.return_value,
                                                    screenshot=True)
        self.assertEqual(db.insert_source.call_args.args[-1], 'mobile')
        db.set_source_mobile.assert_not_called()                       # the phone page is the main capture

    def test_one_capture_per_result_never_a_second_one(self):
        """Since 0023 every page is saved once, in the version of the device of the search. Values of the old
        study setting ("mixed") are no phone search: desktop, and no second capture."""
        for device, expected in (('mobile', ['mobile']), ('desktop', ['desktop']), ('mixed', ['desktop'])):
            db, _, sources = _run(get_sources=[(1, _URL, None, 'DE', device)])
            self.assertEqual(devices(sources), expected, device)
            self.assertFalse(hasattr(type(db), 'set_source_mobile') and db.set_source_mobile.called)

    def test_a_failed_phone_capture_is_not_replaced_by_a_desktop_page(self):
        with patch('test_sources_scraper._make_sources') as make:
            src = MagicMock()
            src.get_result_meta.return_value = {'ip': '1.2.3.4', 'main': _URL}
            src.save_code.return_value = BAD_RESULT
            src.fetch_http_fallback.return_value = None
            make.return_value = src
            db, _, sources = _run(get_sources=[(1, _URL, None, 'DE', 'mobile')])
        self.assertEqual(devices(sources), ['mobile'])

    def test_phone_capture_is_reused_for_the_same_url(self):
        db = _make_db()
        db.get_source_check.side_effect = lambda url, country, device, not_before=None, screenshot=False: 77 if device == 'mobile' else 33
        db, _, sources = _run(get_sources=[(1, _URL, None, 'DE', 'mobile')], db=db)
        sources.save_code.assert_not_called()                          # the phone page exists already
        db.update_result_source.assert_called_once()
        self.assertEqual(db.update_result_source.call_args.args[1], 77)

    def test_images_never_get_a_phone_capture(self):
        db, _, sources = _run(get_sources=[('result_image:4', 'https://x.org/a.jpg', None, 'DE', 'mixed')])
        db.set_source_mobile.assert_not_called()


class TestEmulation(unittest.TestCase):
    def setUp(self):
        self.ns = _definitions(_LIB, {'MOBILE_DEVICE', 'mobile_user_agent', 'desktop_user_agent', 'capture_device',
                                      'emulate_device'}, {'rat_log': MagicMock()})

    def test_phone_before_the_first_page(self):
        driver = MagicMock(capabilities={'browserVersion': '157.0.8103.78'})
        self.ns['emulate_device'](driver, 'mobile')
        calls = {c.args[0]: c.args[1] for c in driver.execute_cdp_cmd.call_args_list}
        self.assertEqual(calls['Emulation.setDeviceMetricsOverride']['width'], 412)
        self.assertTrue(calls['Emulation.setDeviceMetricsOverride']['mobile'])
        self.assertTrue(calls['Emulation.setTouchEmulationEnabled']['enabled'])
        ua = calls['Network.setUserAgentOverride']
        self.assertIn('Mobile Safari', ua['userAgent'])
        self.assertIn('Chrome/157.', ua['userAgent'])                  # the version of the real browser
        self.assertTrue(ua['userAgentMetadata']['mobile'])
        self.assertEqual(ua['userAgentMetadata']['platform'], 'Android')
        self.assertEqual(driver.rat_device, 'mobile')

    def test_desktop_and_mixed_drivers_get_no_phone_but_the_real_chrome_version(self):
        # the light design (local test 2026-11-26: screenshots in dark mode) and the user agent of the real Chrome
        # version (local test 2026-12-04: the fixed "Chrome/119" did not match the client hints of Chrome 158)
        for device in ('desktop', 'mixed', None):
            driver = MagicMock(capabilities={'browserVersion': '158.0.8127.107'})
            self.ns['emulate_device'](driver, device)
            calls = {c.args[0]: c.args[1] for c in driver.execute_cdp_cmd.call_args_list}
            self.assertEqual(sorted(calls), ['Emulation.setEmulatedMedia', 'Network.setUserAgentOverride'])
            ua = calls['Network.setUserAgentOverride']
            self.assertEqual(ua['userAgent'], 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                                              '(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36')
            self.assertFalse(ua['userAgentMetadata']['mobile'])
            self.assertEqual(ua['userAgentMetadata']['platform'], 'Windows')
            self.assertEqual(ua['userAgentMetadata']['brands'][1], {'brand': 'Google Chrome', 'version': '158'})
            self.assertIn({'brand': 'Google Chrome', 'version': '158.0.8127.107'}, ua['userAgentMetadata']['fullVersionList'])
            self.assertEqual(driver.rat_device, 'desktop')

    def test_always_the_light_design(self):
        for device in ('desktop', 'mobile'):
            driver = MagicMock(capabilities={'browserVersion': '157.0.8103.78'})
            self.ns['emulate_device'](driver, device)
            first = driver.execute_cdp_cmd.call_args_list[0]
            self.assertEqual(first.args, ('Emulation.setEmulatedMedia',
                                          {'features': [{'name': 'prefers-color-scheme', 'value': 'light'}]}))

    def test_a_driver_without_the_command_still_works(self):
        driver = MagicMock()
        driver.execute_cdp_cmd.side_effect = Exception('not supported')
        self.ns['emulate_device'](driver, 'desktop')                  # no error
        self.assertEqual(driver.rat_device, 'desktop')

    def test_http_request_as_a_phone(self):
        headers = NS['http_headers']('mobile')
        self.assertIn('Mobile', headers['User-Agent'])
        self.assertEqual(headers['Sec-CH-UA-Mobile'], '?1')
        self.assertEqual(headers['Sec-CH-Prefers-Color-Scheme'], 'light')
        self.assertEqual(NS['http_headers']('desktop')['Sec-CH-Prefers-Color-Scheme'], 'light')
        self.assertIs(NS['http_headers']('desktop'), NS['HTTP_FALLBACK_HEADERS'])

    def test_worker_emulates_before_loading_and_screenshot_uses_the_phone_width(self):
        source = open(_LIB, encoding='utf-8').read()
        worker = source[source.index('def _save_code_worker'):]
        self.assertLess(worker.index('emulate_device(driver, device)'), worker.index('driver.get(url)'))
        shot = source[source.index('def take_screenshot'):source.index('def take_screenshot') + 800]
        self.assertIn("MOBILE_DEVICE['width'] if mobile", shot)


class TestDatabase(unittest.TestCase):
    def _db(self, fetchone=None, rows=()):
        db = DB({}, 'w', 48)
        cur, conn = MagicMock(), MagicMock()
        cur.fetchone.return_value = fetchone
        cur.fetchall.return_value = list(rows)
        conn.cursor.return_value = cur
        return db, conn, cur

    def test_reuse_only_for_the_same_device(self):
        db, conn, cur = self._db()
        with patch.object(DB, 'connect_to_db', return_value=conn):      # called as DB.connect_to_db(self)
            db.get_source_check('https://a', 'Germany', 'mobile')
        sql, params = cur.execute.call_args.args
        self.assertIn("COALESCE(device, 'desktop') = %s", sql)
        self.assertEqual(params, ('https://a', 'Germany', 'mobile'))

    def test_items_come_with_the_device_of_the_search(self):
        db, conn, cur = self._db(fetchone=(1,), rows=[('result:1', 'https://a', 'Germany', 'de', 'mobile')])
        with patch.object(db, 'connect_to_db', return_value=conn):
            claimed = db.get_sources('w')
        # rows without the screenshot column (older query): a screenshot, as before
        self.assertEqual(claimed, [['result:1', 'https://a', 'Germany', 'de', 'mobile', True]])
        sql = cur.execute.call_args_list[1].args[0]
        # the version to save is the device of the search (since 0023_page_device), no study setting
        self.assertIn("COALESCE(r.device, 'desktop') AS device", sql)
        self.assertIn("COALESCE(ras.device, 'desktop') AS device", sql)
        self.assertNotIn('s.device', sql.replace('ras.device', ''))

    def test_no_second_capture_any_more(self):
        self.assertFalse(hasattr(DB, 'set_source_mobile'))


if __name__ == '__main__':
    unittest.main()
