"""
server_side_url() replaces 'localhost' with 127.0.0.1 for requests the server makes itself.
On Windows 'localhost' is tried via IPv6 first, which cost ~2 s per storage request.
Frontend (app/utils/net.py) and backend (rat_net.py) share the same behaviour.
"""
import importlib.util
import os
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(_ROOT, *path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.server_side_url


IMPLEMENTATIONS = {
    'frontend': _load(('rat-frontend', 'app', 'utils', 'net.py'), 'net_frontend'),
    'backend': _load(('rat-backend', 'rat_net.py'), 'net_backend'),
}


class TestServerSideUrl(unittest.TestCase):

    def test_cases(self):
        cases = {
            'http://localhost:5001': 'http://127.0.0.1:5001',
            'http://localhost:5001/upload': 'http://127.0.0.1:5001/upload',
            'https://localhost/storage': 'https://127.0.0.1/storage',
            'http://127.0.0.1:5001': 'http://127.0.0.1:5001',
            'https://storage.example.org/upload': 'https://storage.example.org/upload',
            'https://localhost.example.org/x': 'https://localhost.example.org/x',
            '': '',
            None: None,
        }
        for name, fn in IMPLEMENTATIONS.items():
            for url, expected in cases.items():
                with self.subTest(impl=name, url=url):
                    self.assertEqual(fn(url), expected)


class TestInternalStorageAddress(unittest.TestCase):
    """Docker: the browser loads screenshots from the public address, the server's own requests go internally."""

    def test_public_storage_urls_go_the_internal_way(self):
        from unittest.mock import patch
        fn = IMPLEMENTATIONS['frontend']
        env = {'STORAGE_BASE_URL': 'https://rat-software.org/storage', 'STORAGE_INTERNAL_URL': 'http://storage:5001'}
        with patch.dict(os.environ, env):
            self.assertEqual(fn('https://rat-software.org/storage'), 'http://storage:5001')
            self.assertEqual(fn('https://rat-software.org/storage/'), 'http://storage:5001/')
            self.assertEqual(fn('https://rat-software.org/storage/delete'), 'http://storage:5001/delete')
            self.assertEqual(fn('https://rat-software.org/storage/view/a.zip/html?ticket=x'),
                             'http://storage:5001/view/a.zip/html?ticket=x')
            # other addresses, and look-alikes of the public one, are left alone
            self.assertEqual(fn('https://rat-software.org/storage-other/x'), 'https://rat-software.org/storage-other/x')
            self.assertEqual(fn('https://example.org/storage/x'), 'https://example.org/storage/x')

    def test_without_an_internal_address_nothing_changes(self):
        from unittest.mock import patch
        fn = IMPLEMENTATIONS['frontend']
        with patch.dict(os.environ, {'STORAGE_BASE_URL': 'https://rat-software.org/storage', 'STORAGE_INTERNAL_URL': ''}):
            self.assertEqual(fn('https://rat-software.org/storage/x'), 'https://rat-software.org/storage/x')


if __name__ == '__main__':
    unittest.main()
