"""
Another institution runs its own RAT (docker/README.md, "Running RAT for your institution"): the footer links
(privacy policy, legal notice, contact page), the address that gets the contact form and the users' feedback,
and the name of the Google Sheet with the usage figures come from the settings (config.py), not from the code.
Before, they always pointed to the RAT project at rat-software.org.
"""
from unittest.mock import patch

import pytest

from app import cli

OWN = {'RAT_PRIVACY_URL': 'https://uni.example.edu/privacy', 'RAT_IMPRINT_URL': 'https://uni.example.edu/imprint',
       'RAT_CONTACT_URL': 'https://uni.example.edu/contact', 'RAT_CONTACT_EMAIL': 'rat@uni.example.edu'}


@pytest.fixture
def own_operator(app):
    with patch.dict(app.config, OWN):
        yield


def test_the_defaults_are_the_rat_projects(app):
    assert app.config['RAT_PRIVACY_URL'] == 'https://rat-software.org/privacy/'
    assert app.config['RAT_IMPRINT_URL'] == 'https://rat-software.org/imprint/'
    assert app.config['RAT_CONTACT_EMAIL'] == 'contact@rat-software.org'
    assert app.config['RAT_ANALYTICS_SHEET'] == 'RAT Analytics Dashboard'


def test_the_footer_links_to_the_operator(app, client, own_operator):
    page = client.get('/contact').get_data(as_text=True)
    for url in ('https://uni.example.edu/privacy', 'https://uni.example.edu/imprint', 'https://uni.example.edu/contact'):
        assert f'href="{url}"' in page
    assert 'rat-software.org/privacy' not in page and 'rat-software.org/imprint' not in page


def test_the_contact_form_goes_to_the_operator(app, client, own_operator):
    sent = []
    with patch('app.views.dashboard.mail.send', side_effect=sent.append), \
         patch.dict(app.config, {'WTF_CSRF_ENABLED': False}):
        client.post('/contact', data={'name': 'Ada', 'email': 'ada@example.org', 'message': 'Hello'})
    assert [m.recipients for m in sent] == [['rat@uni.example.edu']]


def test_the_feedback_goes_to_the_operator(app, auth_client, own_operator):
    sent = []
    with patch('app.views.dashboard.mail.send', side_effect=sent.append):
        r = auth_client.post('/submit_feedback', json={'message': 'Nice tool'},
                             headers={'X-CSRFToken': _csrf(auth_client)})
    assert r.get_json()['success'], r.get_json()
    assert [m.recipients for m in sent] == [['rat@uni.example.edu']]


def _csrf(client):
    page = client.get('/dashboard').get_data(as_text=True)
    return page.split('name="csrf-token" content="', 1)[1].split('"', 1)[0]


def test_the_analytics_sheet_has_the_configured_name(app):
    from app.views import dashboard
    opened = []

    class Client:
        def open(self, name):
            opened.append(name)
            raise RuntimeError('stop here')
    with app.app_context(), patch.dict(app.config, {'RAT_ANALYTICS_SHEET': 'Usage of our RAT'}), \
         patch.object(dashboard.ServiceAccountCredentials, 'from_json_keyfile_name', return_value=None), \
         patch.object(dashboard.gspread, 'authorize', return_value=Client()):
        with pytest.raises(RuntimeError):
            dashboard.perform_google_sheets_sync()
    assert opened == ['Usage of our RAT']


@pytest.mark.parametrize('base, settings, status', [
    ('https://tool.rat-software.org', {}, 'ok'),                   # the RAT project's own servers
    ('https://test.rat-software.org', {}, 'ok'),
    ('http://localhost:8080', {}, 'ok'),                           # a local test
    ('https://rat.uni.example.edu', {}, 'warn'),                   # another institution with our links
    ('https://rat.uni.example.edu', OWN, 'ok'),                    # ... with its own
    ('https://rat.uni.example.edu', {**OWN, 'RAT_CONTACT_EMAIL': 'contact@rat-software.org'}, 'warn'),
])
def test_check_setup_warns_about_the_rat_projects_links(app, base, settings, status):
    with app.app_context(), patch.dict(app.config, settings):
        result = cli._operator_check(base)
    assert result[0] == status and result[1] == 'operator'
    if status == 'warn':
        assert 'rat.uni.example.edu' in result[2] and 'docker/web.env' in result[2]
        if settings:
            assert result[2].startswith('RAT_CONTACT_EMAIL still point')


def test_the_mail_server_can_use_starttls(monkeypatch):
    import importlib

    import config
    monkeypatch.setenv('MAIL_USE_TLS', 'True')
    monkeypatch.setenv('MAIL_USE_SSL', 'False')
    try:
        reloaded = importlib.reload(config)
        assert reloaded.Config.MAIL_USE_TLS is True and reloaded.Config.MAIL_USE_SSL is False
    finally:
        monkeypatch.delenv('MAIL_USE_TLS')
        monkeypatch.delenv('MAIL_USE_SSL')
        importlib.reload(config)
