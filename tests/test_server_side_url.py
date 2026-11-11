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


if __name__ == '__main__':
    unittest.main()
