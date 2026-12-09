"""
rat-frontend/config.py: an empty setting counts as a missing one. Docker hands "KEY=" from docker/web.env over as
an empty value; before, it replaced the default (an empty e-mail sender, int('') for MAIL_PORT crashed the start).
"""
import importlib.util
import os
import unittest
from unittest.mock import patch

PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'rat-frontend', 'config.py')


def load(env):
    with patch.dict(os.environ, env):
        spec = importlib.util.spec_from_file_location('config_env_test', PATH)
        mod = importlib.util.module_from_spec(spec)
        with patch('dotenv.load_dotenv'):
            spec.loader.exec_module(mod)
    return mod.Config


class EmptySettingsTest(unittest.TestCase):

    def test_empty_values_fall_back_to_the_defaults(self):
        empty = {k: '' for k in ('MAIL_SERVER', 'MAIL_PORT', 'MAIL_USE_SSL', 'MAIL_USERNAME', 'SECURITY_EMAIL_SENDER',
                                 'EXPORT_RETENTION_DAYS', 'EXPORT_MIN_FREE_MB', 'SAVE_PAGES_DAYS', 'ASSESSMENT_HOLD_HOURS')}
        c = load(empty)
        self.assertEqual((c.MAIL_SERVER, c.MAIL_PORT, c.MAIL_USE_SSL, c.MAIL_USERNAME), ('smtp.resend.com', 465, True, 'resend'))
        self.assertEqual(c.SECURITY_EMAIL_SENDER, 'noreply@yourdomain.com')
        self.assertEqual((c.EXPORT_RETENTION_DAYS, c.EXPORT_MIN_FREE_MB, c.SAVE_PAGES_DAYS, c.ASSESSMENT_HOLD_HOURS),
                         (7, 1024, 14, 3.0))

    def test_set_values_are_used(self):
        c = load({'MAIL_PORT': '587', 'MAIL_USE_SSL': 'False', 'SECURITY_EMAIL_SENDER': 'rat@example.org',
                  'SAVE_PAGES_DAYS': '7'})
        self.assertEqual((c.MAIL_PORT, c.MAIL_USE_SSL, c.SECURITY_EMAIL_SENDER, c.SAVE_PAGES_DAYS),
                         (587, False, 'rat@example.org', 7))


if __name__ == '__main__':
    unittest.main()
