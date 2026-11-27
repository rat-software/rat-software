"""
Unit tests for rat-backend/sources/libs/lib_redirects.py: Google redirect links of older uploads are resolved
to the target address before the page is saved (one request without following the redirect, no network here).
"""
import importlib.util
import os
import unittest

import requests

_LIB_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                         'rat-backend', 'sources', 'libs', 'lib_redirects.py')
_spec = importlib.util.spec_from_file_location('lib_redirects', _LIB_PATH)
redirects = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(redirects)

GOTO = 'https://www.google.de/goto?url=CAESrgEBxCJF1zY1rT7ZOKg3NMtDUMoG'


class FakeResponse:
    def __init__(self, status, location=None):
        self.status_code = status
        self.headers = {'Location': location} if location else {}


class FakeSession:
    """Answers like Google: a 302 with the target, recorded so the tests see what was requested."""
    def __init__(self, answers):
        self.answers = answers
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        answer = self.answers.get(url)
        if isinstance(answer, Exception):
            raise answer
        return answer or FakeResponse(200)


class TestIsRedirectLink(unittest.TestCase):
    def test_google_redirect_links(self):
        for url in (GOTO, 'https://www.google.com/url?q=https://example.org', 'http://google.co.uk/goto?url=x'):
            self.assertTrue(redirects.is_redirect_link(url), url)

    def test_other_links(self):
        for url in ('https://example.org/goto?url=x', 'https://www.google.de/search?q=tee',
                    'https://www.google.de/goto', '/s?tbm=map&gs_ri=maps', '', None,
                    'https://notgoogle.de/goto?url=x', 'https://www.google.de.evil.org/goto?url=x'):
            self.assertFalse(redirects.is_redirect_link(url), url)


class TestResolve(unittest.TestCase):
    def test_goto_link_is_resolved_without_following_it(self):
        s = FakeSession({GOTO: FakeResponse(302, 'https://www.werkenntdenbesten.de/cafe/ahrensburg')})
        self.assertEqual(redirects.resolve(GOTO, session=s), 'https://www.werkenntdenbesten.de/cafe/ahrensburg')
        self.assertEqual(len(s.calls), 1)
        self.assertIs(s.calls[0][1]['allow_redirects'], False)       # the target site is not contacted

    def test_target_in_a_parameter_needs_no_request(self):
        s = FakeSession({})
        url = 'https://www.google.com/url?q=https://example.org/page&sa=U'
        self.assertEqual(redirects.resolve(url, session=s), 'https://example.org/page')
        self.assertEqual(s.calls, [])

    def test_relative_location(self):
        s = FakeSession({GOTO: FakeResponse(302, '/url?q=https://example.org/a')})
        self.assertEqual(redirects.resolve(GOTO, session=s), 'https://example.org/a')

    def test_unresolvable_links_stay_as_they_are(self):
        for answer in (FakeResponse(200), FakeResponse(302), requests.ConnectionError('offline'),
                       FakeResponse(302, 'https://www.google.de/goto?url=other')):
            s = FakeSession({GOTO: answer, 'https://www.google.de/goto?url=other': FakeResponse(200)})
            self.assertEqual(redirects.resolve(GOTO, session=s), GOTO, answer)

    def test_normal_links_are_not_requested(self):
        s = FakeSession({})
        self.assertEqual(redirects.resolve('https://example.org/x', session=s), 'https://example.org/x')
        self.assertEqual(s.calls, [])


if __name__ == '__main__':
    unittest.main()
