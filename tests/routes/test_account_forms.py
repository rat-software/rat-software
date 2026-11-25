"""
Account forms (local test 2026-11-25):

* 1.02: a wrong password must be easy to see: red frame on the field and a red message with an icon
  (templates/security/_macros.html overrides Flask-Security's plain list).
* 1.03 / 1.04: on 127.0.0.1 the server's reCAPTCHA keys get no answer from Google ("The response parameter is
  missing"). RECAPTCHA_DISABLED (set only by start-local.ps1) switches it off; otherwise it is still checked, and
  check-setup fails when it is off on a server.
"""
import importlib.util
import os
from contextlib import contextmanager

_spec = importlib.util.spec_from_file_location(
    'check_setup_helpers', os.path.join(os.path.dirname(__file__), 'test_check_setup.py'))
_helpers = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_helpers)
_run, _storage, _topic = _helpers._run, _helpers._storage, _helpers._topic


@contextmanager
def _config(app, **values):
    old = {k: app.config.get(k) for k in values}
    old_testing = app.testing
    app.config.update(values)
    app.testing = values.get('TESTING', app.testing)
    try:
        yield
    finally:
        app.config.update(old)
        app.testing = old_testing


def test_wrong_password_is_clearly_marked(app, client):
    r = client.post('/login', data={'email': 'admin@example.com', 'password': 'wrong-password'})
    html = r.get_data(as_text=True)
    assert r.status_code == 200
    assert 'is-invalid' in html or 'alert alert-danger' in html
    assert 'fa-circle-exclamation' in html
    assert 'role="alert"' in html


def test_recaptcha_switched_off_for_local_tests(app, client):
    # TESTING off, so Flask-WTF does not skip the check by itself
    with _config(app, TESTING=False, RECAPTCHA_DISABLED=True, RECAPTCHA_PUBLIC_KEY='site-key',
                 RECAPTCHA_PRIVATE_KEY='secret'):
        page = client.get('/reset').get_data(as_text=True)
        assert 'reCAPTCHA is switched off (local test)' in page
        assert 'data-sitekey' not in page
        html = client.post('/reset', data={'email': 'admin@example.com'}).get_data(as_text=True)
        assert 'The response parameter is missing' not in html


def test_recaptcha_still_checked_otherwise(app, client):
    with _config(app, TESTING=False, RECAPTCHA_DISABLED=False, RECAPTCHA_PUBLIC_KEY='site-key',
                 RECAPTCHA_PRIVATE_KEY='secret'):
        page = client.get('/reset').get_data(as_text=True)
        assert 'data-sitekey="site-key"' in page
        html = client.post('/reset', data={'email': 'admin@example.com'}).get_data(as_text=True)
        assert 'The response parameter is missing' in html
        assert 'is-invalid' in html or 'invalid-feedback' in html          # shown clearly as well


def test_check_setup_warns_locally_and_fails_on_a_server(app, tmp_path):
    local = _run(app, tmp_path, _storage(), RECAPTCHA_DISABLED=True, RAT_BASE_URL='http://127.0.0.1:5000')
    assert [s for s, _ in _topic(local, 'recaptcha')] == ['warn']
    server = _run(app, tmp_path, _storage(), RECAPTCHA_DISABLED=True, RAT_BASE_URL='https://rat.example.org')
    assert [s for s, _ in _topic(server, 'recaptcha')] == ['fail']
    normal = _run(app, tmp_path, _storage(), RECAPTCHA_DISABLED=False)
    assert _topic(normal, 'recaptcha') == []
