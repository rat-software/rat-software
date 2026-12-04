"""
Log messages of the backend are plain text: the central log (admin page) shows them in a table, and tabs from the
old tab-separated log files made lines like "Reset <tab> <tab> sources <tab>" (local test 2026-12-04).
"""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BACKEND = os.path.join(ROOT, 'rat-backend')
# a log call or a "log = ..." message whose text holds the escape \t
LOG_WITH_TAB = re.compile(r'(rat_log\.\w+\(|write_to_log\(|\blog\s*=)[^\n]*\\t')


class TestNoTabsInLogMessages(unittest.TestCase):
    def test_backend_log_messages_have_no_tabs(self):
        found = []
        for folder, _, files in os.walk(BACKEND):
            if 'node_modules' in folder or '__pycache__' in folder:
                continue
            for name in files:
                if not name.endswith('.py') or name.startswith('test_'):
                    continue
                path = os.path.join(folder, name)
                with open(path, encoding='utf-8', errors='replace') as f:
                    for number, line in enumerate(f, 1):
                        if LOG_WITH_TAB.search(line):
                            found.append(f'{os.path.relpath(path, ROOT)}:{number}: {line.strip()[:100]}')
        self.assertEqual(found, [])


if __name__ == '__main__':
    unittest.main()
