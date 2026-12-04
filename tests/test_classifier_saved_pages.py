"""
Classifiers and saved pages (local test 2026-11-20, classification stuck at 99 %):

* A page that was saved (sources progress 1) is classified even if error_code holds a note, e.g. "Captured manually
  in the browser with the RAT extension" or "Content found despite status code 403". Before, SEO, GEO and
  readability all skipped such pages.
* A classifier never stores NULL as its result: NULL counted neither as finished (frontend) nor as to be redone
  (backend), so the study stayed at 99 %. Old NULL rows are picked up again.
"""
import importlib.util
import os
import sys
import unittest
from unittest.mock import MagicMock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLF = os.path.join(ROOT, 'rat-backend', 'classifier')
NOTE = ('Captured manually in the browser with the RAT extension (2026-11-20T12:49:19.498Z); before: Content found '
        'despite status code 403: Substantial content detected; Blocked by anti-bot page (cloudflare); ')


def _base():
    sys.path.insert(0, os.path.join(CLF, 'classifiers'))
    spec = importlib.util.spec_from_file_location('classifier_base_saved', os.path.join(CLF, 'classifiers', 'classifier.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.Classifier


def _result(**kw):
    r = {'id': 'result:14274', 'fk_column': 'result', 'url': 'https://e.org/a', 'main': 'https://e.org',
         'status_code': 200, 'error_code': NOTE, 'file_path': 'abc.zip', 'content_type': 'text/html', 'query': 'q'}
    r.update(kw)
    return r


class TestSavedPagesAreClassified(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.Classifier = _base()

    def _clf(self, value='42'):
        Classifier = self.Classifier

        class Probe(Classifier):
            def get_indicators(self, result, helper):
                return {'n': 1}

            def process_result(self, result, indicators=None):
                return value
        db = MagicMock()
        return Probe(classifier_id=4, db=db, job_server='srv'), db

    def test_a_note_in_error_code_is_no_reason_to_skip(self):
        clf, _ = self._clf()
        self.assertIsNone(clf.page_skip_reason(_result()))
        self.assertIsNone(clf.page_skip_reason(_result(status_code=403)))

    def test_no_saved_file_is_a_reason(self):
        clf, _ = self._clf()
        self.assertEqual(clf.page_skip_reason(_result(file_path=None)), 'No saved page')
        self.assertEqual(clf.page_skip_reason(_result(file_path='error')), 'No saved page')
        self.assertIsNone(clf.page_skip_reason({'fk_column': 'result_ai', 'answer': 'x'}))

    def test_text_is_extracted_from_a_manually_captured_page(self):
        clf, _ = self._clf()
        helper = MagicMock()
        helper.decode_code.return_value = '<html><body><p>Enton ist ein Pokemon.</p><script>x()</script></body></html>'
        text, reason = clf.extract_clean_text(_result(), helper)
        self.assertIsNone(reason)
        self.assertEqual(text, 'Enton ist ein Pokemon.')

    def test_a_result_of_none_is_stored_as_error_not_null(self):
        clf, db = self._clf(value=None)
        clf.classify_results([_result()], MagicMock(decode_code=MagicMock(return_value='<p>x</p>')))
        db.update_classification_result.assert_called_once_with('error', 'result:14274', 4)

    def test_a_normal_result_is_stored(self):
        clf, db = self._clf(value='42')
        clf.classify_results([_result()], MagicMock(decode_code=MagicMock(return_value='<p>x</p>')))
        db.update_classification_result.assert_called_once_with('42', 'result:14274', 4)


class TestLogNamesTheClassifier(unittest.TestCase):
    """Local test 2026-12-04: with several classifiers at work, "Classification result for result:14344: 45.8" and
    "...: 78.25" stood in the log without saying which classifier wrote them."""

    def test_every_line_names_the_classifier(self):
        Classifier = _base()

        class SeoScore(Classifier):
            def get_indicators(self, result, helper):
                return {'n': 1}

            def process_result(self, result, indicators=None):
                return '45.8'
        SeoScore.__module__ = 'classifiers.seo_score.seo_score'       # as the runner imports it
        clf = SeoScore(classifier_id=4, db=MagicMock(), job_server='srv')
        self.assertEqual(clf.name, 'seo_score')
        log = MagicMock()
        globals_ = Classifier.classify_results.__globals__
        saved = globals_['rat_log']
        globals_['rat_log'] = log
        try:
            clf.classify_results([_result()], MagicMock(decode_code=MagicMock(return_value='<p>x</p>')))
        finally:
            globals_['rat_log'] = saved
        lines = [c.args[0] for c in log.info.call_args_list]
        self.assertIn('seo_score | Remaining: 0 | ID: result:14274', lines)
        self.assertIn('✅ seo_score: classification result for result:14274: 45.8', lines)

    def test_a_class_outside_the_folders_is_named_by_its_class(self):
        Classifier = _base()

        class Probe(Classifier):
            pass
        self.assertEqual(Probe().name, 'Probe')


class TestClassifierSources(unittest.TestCase):

    def _src(self, *rel):
        return open(os.path.join(CLF, *rel), encoding='utf-8').read()

    def test_seo_and_geo_use_the_shared_rule(self):
        seo = self._src('classifiers', 'seo_score', 'seo_score.py')
        geo = self._src('classifiers', 'geo_score', 'geo_score.py')
        for src in (seo, geo):
            self.assertIn('self.page_skip_reason(result)', src)
            self.assertNotIn('status_code != 200 or error_code', src)

    def test_seo_never_returns_none(self):
        seo = self._src('classifiers', 'seo_score', 'seo_score.py')
        body = seo[seo.index('def process_result'):seo.index('def get_indicators')]
        self.assertNotIn('return None', body)

    def test_old_null_results_are_classified_again(self):
        self.assertIn('cr.id IS NULL OR cr.value IS NULL OR', self._src('libs', 'lib_db.py'))


if __name__ == '__main__':
    unittest.main()
