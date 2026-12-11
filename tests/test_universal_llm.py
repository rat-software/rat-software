"""
Unit tests for the source content of the Universal LLM classifier
(rat-backend/classifier/classifiers/universal_llm/universal_llm.py):
input formats (clean text / raw HTML), extraction, caching and the user message.

openai, local_llm and lib_helper are stubbed; no network, database or model is used.
"""

import importlib.util
import json
import os
import sys
import types
import unittest
from unittest.mock import MagicMock, patch

_CLASSIFIERS_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    'rat-backend', 'classifier', 'classifiers',
)


def _load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _load_universal_llm_module():
    """
    Import universal_llm.py with the real Classifier base class (classifier.py) and stubs for
    openai, local_llm and lib_helper. sys.modules is restored afterwards.
    """
    lib_helper = types.ModuleType('lib_helper')
    lib_helper.Helper = type('Helper', (), {})

    openai_stub = types.ModuleType('openai')
    for error in ('BadRequestError', 'APIConnectionError', 'InternalServerError', 'APITimeoutError'):
        setattr(openai_stub, error, type(error, (Exception,), {}))
    openai_stub.OpenAI = MagicMock(name='OpenAI')

    local_llm = types.ModuleType('local_llm')
    local_llm.is_local_base_url = lambda base_url: False
    local_llm.LocalLlmBackend = MagicMock(name='LocalLlmBackend')

    with patch.dict(sys.modules, {'lib_helper': lib_helper, 'openai': openai_stub, 'local_llm': local_llm}):
        sys.modules['classifier'] = _load_module('classifier', os.path.join(_CLASSIFIERS_DIR, 'classifier.py'))
        return _load_module('universal_llm_under_test',
                            os.path.join(_CLASSIFIERS_DIR, 'universal_llm', 'universal_llm.py'))


ulm = _load_universal_llm_module()

_HTML = ('<html><head><title>Test</title><style>p {color: red}</style>'
         '<script>var tracking = 1;</script></head>'
         '<body><p>Hello <a href="https://amzn.to/3xyz" rel="sponsored">world</a></p></body></html>')


def _classifier():
    return ulm.UniversalLlm(classifier_id=7, db=MagicMock(), job_server='test')


def _helper(code=_HTML):
    helper = MagicMock()
    helper.decode_code.return_value = code
    return helper


def _organic(**kwargs):
    result = {'id': 'result:1', 'fk_column': 'result', 'status_code': 200,
              'error_code': None, 'file_path': 'abc.zip'}
    result.update(kwargs)
    return result


# ─────────────────────────────────────────────────────────────────────────────
# Input format of a task
# ─────────────────────────────────────────────────────────────────────────────

class TestGetInputFormat(unittest.TestCase):

    def test_default_is_text(self):
        for task in ({}, {'input_format': None}, {'input_format': ''}):
            with self.subTest(task=task):
                self.assertEqual(ulm.get_input_format(task), ulm.INPUT_FORMAT_TEXT)

    def test_html(self):
        for value in ('html', 'HTML', ' html '):
            with self.subTest(value=value):
                self.assertEqual(ulm.get_input_format({'input_format': value}), ulm.INPUT_FORMAT_HTML)

    def test_unknown_format_falls_back_to_text(self):
        self.assertEqual(ulm.get_input_format({'input_format': 'markdown'}), ulm.INPUT_FORMAT_TEXT)


class TestBuildUserMessage(unittest.TestCase):

    def test_text(self):
        self.assertEqual(ulm.build_user_message('Rate it.', 'Hello world', 'text'),
                         'Rate it.\n\nText:\nHello world')

    def test_html(self):
        self.assertEqual(ulm.build_user_message('Rate it.', '<p>Hi</p>', 'html'),
                         'Rate it.\n\nHTML:\n<p>Hi</p>')


# ─────────────────────────────────────────────────────────────────────────────
# Raw HTML extraction
# ─────────────────────────────────────────────────────────────────────────────

class TestExtractRawHtml(unittest.TestCase):

    def test_organic_result_returns_unmodified_source(self):
        helper = _helper()
        html, error = _classifier().extract_raw_html(_organic(), helper)
        self.assertEqual(html, _HTML)
        self.assertIsNone(error)
        helper.decode_code.assert_called_once_with('abc.zip')

    def test_ai_source_returns_unmodified_source(self):
        html, error = _classifier().extract_raw_html(_organic(fk_column='result_ai_source'), _helper())
        self.assertEqual((html, error), (_HTML, None))

    def test_http_and_scraper_errors(self):
        cases = [(_organic(status_code=404), 'HTTP error 404'),
                 (_organic(error_code='timeout'), 'Error code timeout')]
        for result, reason in cases:
            with self.subTest(reason=reason):
                helper = _helper()
                self.assertEqual(_classifier().extract_raw_html(result, helper), (None, reason))
                helper.decode_code.assert_not_called()

    def test_missing_or_empty_file(self):
        for result, code in ((_organic(file_path=None), _HTML), (_organic(), ''), (_organic(), '  \n')):
            with self.subTest(file_path=result['file_path'], code=code):
                self.assertEqual(_classifier().extract_raw_html(result, _helper(code)),
                                 (None, 'No content in file'))

    def test_ai_answers_are_returned_unchanged(self):
        answer = '<p>**Answer** with <a href="https://example.com">source</a>\nand a new line</p>'
        for fk_column in ('result_ai', 'result_chatbot'):
            with self.subTest(fk_column=fk_column):
                result = {'id': f'{fk_column}:1', 'fk_column': fk_column, 'answer': answer}
                self.assertEqual(_classifier().extract_raw_html(result, _helper()), (answer, None))

    def test_empty_ai_answer(self):
        for answer in (None, '', '   '):
            with self.subTest(answer=answer):
                result = {'id': 'result_ai:1', 'fk_column': 'result_ai', 'answer': answer}
                self.assertEqual(_classifier().extract_raw_html(result, _helper()),
                                 (None, 'AI answer is empty'))

    def test_unknown_result_type(self):
        self.assertEqual(_classifier().extract_raw_html({'fk_column': 'other'}, _helper()),
                         (None, 'Unknown result type: other'))


# ─────────────────────────────────────────────────────────────────────────────
# Content passed to the LLM
# ─────────────────────────────────────────────────────────────────────────────

class TestGetLlmInput(unittest.TestCase):

    def test_text_format_uses_clean_text(self):
        content = _classifier().get_llm_input(_organic(), _helper(), 'text', 3000)
        self.assertEqual(content, 'Test Hello world')

    def test_html_format_uses_raw_html(self):
        content = _classifier().get_llm_input(_organic(), _helper(), 'html', 3000)
        self.assertEqual(content, _HTML)

    def test_content_is_cut_to_max_context(self):
        self.assertEqual(_classifier().get_llm_input(_organic(), _helper(), 'html', 12), _HTML[:12])
        self.assertEqual(_classifier().get_llm_input(_organic(), _helper(), 'text', 4), 'Test')

    def test_failed_source_gives_empty_input(self):
        for input_format in ('text', 'html'):
            with self.subTest(input_format=input_format):
                self.assertEqual(
                    _classifier().get_llm_input(_organic(status_code=500), _helper(), input_format, 3000), '')

    def test_content_is_cached_per_format_and_untruncated(self):
        # Several tasks of a study share the result: each format is extracted once, and a short
        # max_context of one task must not cut the content for the next task
        classifier, helper, result = _classifier(), _helper(), _organic()
        self.assertEqual(classifier.get_llm_input(result, helper, 'html', 10), _HTML[:10])
        self.assertEqual(classifier.get_llm_input(result, helper, 'html', 3000), _HTML)
        self.assertEqual(classifier.get_llm_input(result, helper, 'text', 3000), 'Test Hello world')
        self.assertEqual(classifier.get_llm_input(result, helper, 'text', 3000), 'Test Hello world')
        self.assertEqual(helper.decode_code.call_count, 2)


# ─────────────────────────────────────────────────────────────────────────────
# classify_results: content of the API request
# ─────────────────────────────────────────────────────────────────────────────

class TestClassifyResultsInput(unittest.TestCase):

    def _run(self, tasks, result):
        """Run classify_results() for one result; returns the user messages sent to the API."""
        db = MagicMock()
        db.connect_to_db.return_value.__enter__.return_value.cursor.return_value.fetchall.return_value = []
        db._parse_id.side_effect = lambda result_id: tuple(result_id.split(':'))
        db.get_study_llm_config.return_value = json.dumps(tasks)
        db.lock_llm_indicator.return_value = True
        db.count_indicators.return_value = len(tasks)
        classifier = ulm.UniversalLlm(classifier_id=7, db=db, job_server='test')

        response = MagicMock()
        response.choices[0].message.content = '{"label": "ok"}'
        response.choices[0].finish_reason = 'stop'
        client = MagicMock()
        client.chat.completions.create.return_value = response

        with patch.object(ulm, 'OpenAI', return_value=client), \
                patch.object(ulm.UniversalLlm, 'get_study_id', return_value=1), \
                patch.object(ulm.UniversalLlm, 'insert_indicator') as insert_indicator:
            classifier.classify_results([result], _helper())

        messages = [c.kwargs['messages'][1]['content'] for c in client.chat.completions.create.call_args_list]
        return messages, insert_indicator

    def _task(self, name, **kwargs):
        task = {'display_name': name, 'model': 'test-model', 'base_url': 'https://api.example.com/v1',
                'api_key': 'key', 'prompt': 'Classify {query}.', 'max_context': 3000}
        task.update(kwargs)
        return task

    def test_tasks_with_text_and_html_input(self):
        tasks = [self._task('text_task'), self._task('html_task', input_format='html')]
        messages, insert_indicator = self._run(tasks, _organic(query='shoes'))
        self.assertEqual(messages, ['Classify shoes.\n\nText:\nTest Hello world',
                                    f'Classify shoes.\n\nHTML:\n{_HTML}'])
        insert_indicator.assert_any_call('LLM_html_task', '{"label": "ok"}', 'result:1')

    def test_source_without_content_is_not_sent(self):
        tasks = [self._task('html_task', input_format='html')]
        messages, insert_indicator = self._run(tasks, _organic(status_code=404))
        self.assertEqual(messages, [])
        insert_indicator.assert_called_once_with('LLM_html_task', 'source_failed', 'result:1')


if __name__ == '__main__':
    unittest.main()
