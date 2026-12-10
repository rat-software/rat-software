"""
Pages only classifiers use are saved as HTML, without a screenshot (rat-backend/sources):
- the backend query says per page whether people assess it (assessable result types of the study)
- the scraper passes that on to save_code(screenshot=...); take_screenshot then returns nothing at once
- a page people assess never reuses a copy saved as HTML only
Screenshots are about 96 % of the storage (local measurement 2026-12-10); no classifier uses them.
"""
import unittest
from unittest.mock import MagicMock, patch

from test_sources_capture import _LIB, _definitions
from test_sources_hardening import DB
from test_sources_scraper import _URL, _run


class TestScraper(unittest.TestCase):
    def test_pages_only_classifiers_use_are_saved_without_a_screenshot(self):
        db, _, sources = _run(get_sources=[(1, _URL, None, 'DE', 'desktop', False)])
        self.assertEqual([c.kwargs.get('screenshot') for c in sources.save_code.call_args_list], [False])
        self.assertFalse(db.get_source_check.call_args.kwargs['screenshot'])

    def test_pages_people_assess_get_a_screenshot(self):
        db, _, sources = _run(get_sources=[(1, _URL, None, 'DE', 'desktop', True)])
        self.assertEqual([c.kwargs.get('screenshot') for c in sources.save_code.call_args_list], [True])
        self.assertTrue(db.get_source_check.call_args.kwargs['screenshot'])

    def test_older_rows_get_a_screenshot(self):
        _, _, sources = _run(get_sources=[(1, _URL, None, 'DE', 'desktop')])
        self.assertEqual([c.kwargs.get('screenshot') for c in sources.save_code.call_args_list], [True])


class TestTakeScreenshot(unittest.TestCase):
    def test_returns_nothing_at_once_without_touching_the_browser(self):
        ns = _definitions(_LIB, {'take_screenshot'}, {}, cls='Sources')
        driver = MagicMock(rat_no_screenshot=True)
        self.assertEqual(ns['take_screenshot'](MagicMock(), driver), b"")
        self.assertEqual(driver.method_calls, [])


class TestDatabase(unittest.TestCase):
    def _db(self, rows=()):
        db = DB({}, 'w', 48)
        cur, conn = MagicMock(), MagicMock()
        cur.fetchone.return_value = (1,)
        cur.fetchall.return_value = list(rows)
        conn.cursor.return_value = cur
        return db, conn, cur

    def test_items_say_whether_people_assess_the_page(self):
        db, conn, cur = self._db(rows=[('result:1', 'https://a', 'Germany', 'de', 'desktop', False),
                                       ('result_ai_source:2', 'https://b', 'Germany', 'de', 'desktop', True)])
        with patch.object(db, 'connect_to_db', return_value=conn):
            claimed = db.get_sources('w')
        self.assertEqual([c[5] for c in claimed], [False, True])
        sql = cur.execute.call_args_list[1].args[0]
        self.assertIn("LIKE '%%,organic,%%') AS screenshot", sql)
        self.assertIn("LIKE '%%,ai_source,%%') AS screenshot", sql)
        self.assertIn("TRUE AS screenshot", sql)                     # image downloads as before
        self.assertIn("SELECT composite_id, url, country_name, code, device, screenshot", sql)

    def test_a_page_people_assess_never_reuses_an_html_only_copy(self):
        for screenshot, excluded in ((True, True), (False, False)):
            db, conn, cur = self._db()
            cur.fetchone.return_value = None
            with patch.object(DB, 'connect_to_db', return_value=conn):
                db.get_source_check('https://a', 'Germany', 'desktop', screenshot=screenshot)
            sql = cur.execute.call_args.args[0]
            self.assertEqual("capture_status IS DISTINCT FROM 'partial'" in sql, excluded)


if __name__ == '__main__':
    unittest.main()
