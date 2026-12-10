"""
Whether people assess a saved page (rat-backend/sources):
- the backend query says per page whether people assess its result type (assessable result types of the study)
- every page is saved with a screenshot; the frontend removes the screenshots of pages only classifiers use
  after STORAGE_STRIP_SCREENSHOTS_DAYS (rat-frontend/app/utils/page_retention.py)
- a page people assess never reuses a copy without screenshot
"""
import unittest
from unittest.mock import MagicMock, patch

from test_sources_hardening import DB
from test_sources_scraper import _URL, _run


class TestScraper(unittest.TestCase):
    def test_every_page_gets_a_screenshot(self):
        for assessed in (False, True):
            _, _, sources = _run(get_sources=[(1, _URL, None, 'DE', 'desktop', assessed)])
            self.assertNotIn('screenshot', sources.save_code.call_args.kwargs)

    def test_reuse_rule_follows_whether_people_assess_the_page(self):
        for row, expected in (((1, _URL, None, 'DE', 'desktop', False), False),
                              ((1, _URL, None, 'DE', 'desktop', True), True),
                              ((1, _URL, None, 'DE', 'desktop'), True)):         # older rows
            db, _, _ = _run(get_sources=[row])
            self.assertEqual(db.get_source_check.call_args.kwargs['screenshot'], expected)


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
