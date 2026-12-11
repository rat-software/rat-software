"""
Unit tests for rat-backend/query_sampler/qs_config.py

The query sampler reads its Google Ads settings from query_sampler/.env
(environment variables win). google-ads.yaml remains a fallback for the
API credentials of existing installations.
"""
import importlib.util
import os
import tempfile
import unittest
from unittest.mock import MagicMock, patch

_QS_CONFIG = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    'rat-backend', 'query_sampler', 'qs_config.py',
)

_ALL_KEYS = [
    'GOOGLE_ADS_CUSTOMER_ID', 'GOOGLE_ADS_LOGIN_CUSTOMER_ID', 'GOOGLE_ADS_DEVELOPER_TOKEN',
    'GOOGLE_ADS_CLIENT_ID', 'GOOGLE_ADS_CLIENT_SECRET', 'GOOGLE_ADS_REFRESH_TOKEN',
]

_FULL = {
    'GOOGLE_ADS_CUSTOMER_ID': '123-456-7890',
    'GOOGLE_ADS_DEVELOPER_TOKEN': 'dev',
    'GOOGLE_ADS_CLIENT_ID': 'cid',
    'GOOGLE_ADS_CLIENT_SECRET': 'csecret',
    'GOOGLE_ADS_REFRESH_TOKEN': 'rtoken',
}


def _load(env):
    """Load qs_config with a clean environment (no .env file is read)."""
    clean = {k: v for k, v in os.environ.items() if k not in _ALL_KEYS}
    clean.update(env)
    with patch.dict(os.environ, clean, clear=True):
        spec = importlib.util.spec_from_file_location('qs_config_test', _QS_CONFIG)
        mod = importlib.util.module_from_spec(spec)
        with patch.object(os.path, 'exists', side_effect=lambda p: False if p.endswith('.env') else os.path.isfile(p)):
            spec.loader.exec_module(mod)
    return mod


class TestCustomerId(unittest.TestCase):

    def test_dashes_are_removed(self):
        mod = _load({})
        with patch.dict(os.environ, {'GOOGLE_ADS_CUSTOMER_ID': '123-456-7890'}):
            self.assertEqual(mod.get_customer_id(), '1234567890')

    def test_missing_id_names_the_setting(self):
        mod = _load({})
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop('GOOGLE_ADS_CUSTOMER_ID', None)
            with self.assertRaises(mod.QuerySamplerConfigError) as ctx:
                mod.get_customer_id()
        self.assertIn('GOOGLE_ADS_CUSTOMER_ID', str(ctx.exception))
        self.assertIn('.env', str(ctx.exception))

    def test_placeholder_counts_as_missing(self):
        mod = _load({})
        with patch.dict(os.environ, {'GOOGLE_ADS_CUSTOMER_ID': 'your_customer_id'}):
            with self.assertRaises(mod.QuerySamplerConfigError):
                mod.get_customer_id()

    def test_non_numeric_id_is_rejected(self):
        mod = _load({})
        with patch.dict(os.environ, {'GOOGLE_ADS_CUSTOMER_ID': '12ab'}):
            with self.assertRaises(mod.QuerySamplerConfigError):
                mod.get_customer_id()


class TestClientCreation(unittest.TestCase):

    def test_client_built_from_env(self):
        mod = _load({})
        client_cls = MagicMock()
        with patch.dict(os.environ, {**_FULL, 'GOOGLE_ADS_LOGIN_CUSTOMER_ID': '999-000-1111'}):
            mod.create_google_ads_client(client_cls)
        config = client_cls.load_from_dict.call_args[0][0]
        self.assertEqual(config, {
            'developer_token': 'dev', 'client_id': 'cid', 'client_secret': 'csecret',
            'refresh_token': 'rtoken', 'use_proto_plus': True, 'login_customer_id': '9990001111',
        })
        client_cls.load_from_storage.assert_not_called()

    def test_falls_back_to_yaml(self):
        mod = _load({})
        client_cls = MagicMock()
        with tempfile.NamedTemporaryFile('w', suffix='.yaml', delete=False) as f:
            yaml_path = f.name
        try:
            mod.LEGACY_YAML = yaml_path
            env = {k: v for k, v in os.environ.items() if k not in _ALL_KEYS}
            with patch.dict(os.environ, env, clear=True):
                mod.create_google_ads_client(client_cls)
            client_cls.load_from_storage.assert_called_once_with(yaml_path)
        finally:
            os.remove(yaml_path)

    def test_missing_credentials_are_listed(self):
        mod = _load({})
        mod.LEGACY_YAML = os.path.join(tempfile.gettempdir(), 'does-not-exist.yaml')
        env = {k: v for k, v in os.environ.items() if k not in _ALL_KEYS}
        env['GOOGLE_ADS_DEVELOPER_TOKEN'] = 'dev'
        with patch.dict(os.environ, env, clear=True):
            with self.assertRaises(mod.QuerySamplerConfigError) as ctx:
                mod.create_google_ads_client(MagicMock())
        msg = str(ctx.exception)
        self.assertIn('GOOGLE_ADS_CLIENT_ID', msg)
        self.assertIn('GOOGLE_ADS_REFRESH_TOKEN', msg)
        self.assertNotIn('GOOGLE_ADS_DEVELOPER_TOKEN', msg)


class RefreshError(Exception):
    """Stand-in for google.auth.exceptions.RefreshError (matched by class name)."""


class TestRejectedCredentials(unittest.TestCase):

    def _create_with_error(self, detail):
        mod = _load({})
        client_cls = MagicMock()
        client_cls.load_from_dict.side_effect = RefreshError(detail, {'error': detail.split(':')[0]})
        with patch.dict(os.environ, _FULL):
            with self.assertRaises(mod.QuerySamplerConfigError) as ctx:
                mod.create_google_ads_client(client_cls)
        return str(ctx.exception)

    def test_invalid_grant_explains_new_refresh_token(self):
        msg = self._create_with_error('invalid_grant: Bad Request')
        self.assertIn('invalid_grant', msg)
        self.assertIn('GOOGLE_ADS_REFRESH_TOKEN', msg)
        self.assertIn('generate_user_credentials.py', msg)
        self.assertIn('query_sampler/.env', msg)

    def test_invalid_client_points_to_client_id_and_secret(self):
        msg = self._create_with_error('invalid_client: Unauthorized')
        self.assertIn('GOOGLE_ADS_CLIENT_SECRET', msg)

    def test_other_errors_are_not_swallowed(self):
        mod = _load({})
        client_cls = MagicMock()
        client_cls.load_from_dict.side_effect = ValueError('kaputt')
        with patch.dict(os.environ, _FULL):
            with self.assertRaises(ValueError):
                mod.create_google_ads_client(client_cls)


class TransportError(Exception):
    """Stand-in for google.auth.exceptions.TransportError (matched by class name)."""


class TestGoogleUnreachable(unittest.TestCase):
    """A dropped connection during the token refresh is not a configuration error."""

    def test_transport_error_becomes_connection_error(self):
        mod = _load({})
        client_cls = MagicMock()
        client_cls.load_from_dict.side_effect = TransportError(
            "('Connection aborted.', RemoteDisconnected('Remote end closed connection without response'))")
        with patch.dict(os.environ, _FULL):
            with self.assertRaises(mod.QuerySamplerConnectionError) as ctx:
                mod.create_google_ads_client(client_cls)
        msg = str(ctx.exception)
        self.assertIn('could not be reached', msg)
        self.assertIn('Connection aborted', msg)
        self.assertNotIsInstance(ctx.exception, mod.QuerySamplerConfigError)


class TestEnvFile(unittest.TestCase):

    def test_env_file_is_read_without_overriding_real_env(self):
        mod = _load({})
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, '.env')
            with open(path, 'w', encoding='utf-8') as f:
                f.write('# comment\nGOOGLE_ADS_CUSTOMER_ID=111\nGOOGLE_ADS_CLIENT_ID=from_file\n')
            env = {k: v for k, v in os.environ.items() if k not in _ALL_KEYS}
            env['GOOGLE_ADS_CLIENT_ID'] = 'from_env'
            with patch.dict(os.environ, env, clear=True):
                mod.load_env(path)
                self.assertEqual(os.environ['GOOGLE_ADS_CUSTOMER_ID'], '111')
                self.assertEqual(os.environ['GOOGLE_ADS_CLIENT_ID'], 'from_env')


class TestTemplate(unittest.TestCase):

    def test_template_lists_all_settings_with_placeholders(self):
        tpl = os.path.join(os.path.dirname(_QS_CONFIG), '.env.tpl')
        with open(tpl, encoding='utf-8') as f:
            text = f.read()
        for key in _ALL_KEYS:
            self.assertIn(f'{key}=', text)
        self.assertIn('GOOGLE_ADS_CUSTOMER_ID=your_customer_id', text)


class TestReadiness(unittest.TestCase):
    """readiness(): whether the frontend may offer query sampler studies (without asking Google)."""

    def _readiness(self, env, yaml=False):
        mod = _load({})
        mod.LEGACY_YAML = __file__ if yaml else os.path.join(tempfile.gettempdir(), 'does-not-exist.yaml')
        clean = {k: v for k, v in os.environ.items() if k not in _ALL_KEYS}
        clean.update(env)
        with patch.dict(os.environ, clean, clear=True):
            return mod.readiness()

    def test_everything_set(self):
        self.assertEqual(self._readiness(_FULL), (True, 'Google Ads access is set up'))

    def test_nothing_set(self):
        ok, detail = self._readiness({})
        self.assertFalse(ok)
        self.assertIn('GOOGLE_ADS_CUSTOMER_ID', detail)

    def test_a_missing_credential_is_named(self):
        env = dict(_FULL)
        del env['GOOGLE_ADS_REFRESH_TOKEN']
        ok, detail = self._readiness(env)
        self.assertFalse(ok)
        self.assertIn('GOOGLE_ADS_REFRESH_TOKEN', detail)
        self.assertNotIn('GOOGLE_ADS_CLIENT_ID', detail)

    def test_placeholders_count_as_missing(self):
        ok, _ = self._readiness(dict(_FULL, GOOGLE_ADS_DEVELOPER_TOKEN='your_developer_token'))
        self.assertFalse(ok)

    def test_the_older_google_ads_yaml_counts(self):
        self.assertTrue(self._readiness({'GOOGLE_ADS_CUSTOMER_ID': '1234567890'}, yaml=True)[0])


if __name__ == '__main__':
    unittest.main()
