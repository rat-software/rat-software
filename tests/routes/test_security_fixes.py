"""
Security fixes in the frontend and storage service:
- researcher texts (markdown) are sanitized, collected URLs never become javascript: links
- flash messages are escaped (user input such as an e-mail address cannot inject HTML)
- the upload confirmation only imports/deletes the file uploaded for that study in this session
- archived pages from the storage service run sandboxed; no placeholder API key is accepted
- SECRET_KEY / SECURITY_PASSWORD_SALT are required
"""
import importlib.util
import io
import os
import subprocess
import sys

import pytest

from app import app as flask_app


class TestMarkdown:
    render = staticmethod(flask_app.jinja_env.filters['markdown'])

    def test_formatting_links_and_images_stay(self):
        html = str(self.render('**bold** [site](https://example.org) ![logo](https://example.org/l.png)\n\n| a |\n|---|\n| 1 |'))
        assert '<strong>bold</strong>' in html
        assert 'href="https://example.org"' in html and 'src="https://example.org/l.png"' in html
        assert '<table>' in html

    @pytest.mark.parametrize('evil', [
        '<script>alert(1)</script>',
        '<img src=x onerror="alert(1)">',
        '[click](javascript:alert(1))',
        '<a href="javascript:alert(1)">x</a>',
        '<iframe src="https://evil.example"></iframe>',
        '<div style="background:url(javascript:alert(1))">x</div>',
    ])
    def test_code_is_removed(self, evil):
        html = str(self.render(evil)).lower()
        assert '<script' not in html and 'onerror' not in html and 'javascript:' not in html
        assert '<iframe' not in html and 'style=' not in html


@pytest.mark.parametrize('url,expected', [
    ('https://example.org/a', 'https://example.org/a'),
    ('  http://example.org ', 'http://example.org'),
    ('javascript:alert(1)', '#'),
    ('JaVaScRiPt:alert(1)', '#'),
    ('data:text/html,<script>', '#'),
    ('/relative', '#'),
    (None, '#'),
])
def test_safe_href(url, expected):
    assert flask_app.jinja_env.filters['safe_href'](url) == expected


def test_flash_messages_are_escaped(app):
    from flask import flash, render_template_string
    with app.test_request_context('/'):
        flash('<img src=x onerror=alert(1)>', 'info')
        html = render_template_string('{% extends "master.html" %}')
    assert '<img src=x onerror' not in html
    assert '&lt;img src=x onerror=alert(1)&gt;' in html


class TestUploadConfirmation:
    def test_foreign_file_name_is_neither_imported_nor_deleted(self, auth_client, study_id, tmp_path, monkeypatch):
        import app.views.study as study_view
        victim = tmp_path / 'important.txt'
        victim.write_text('keep me')
        monkeypatch.setattr(study_view, 'UPLOAD_FOLDER', str(tmp_path / 'uploads'))
        os.makedirs(tmp_path / 'uploads')
        for name in ('../important.txt', str(victim), 'important.txt'):
            r = auth_client.post(f'/study/{study_id}/confirm_upload', data={'filename': name, 'submit': 'Confirm'})
            assert r.status_code == 302
        assert victim.read_text() == 'keep me'

    def test_own_upload_is_imported(self, auth_client, study_id, tmp_path, monkeypatch):
        import app.views.study as study_view
        uploads = tmp_path / 'uploads'
        os.makedirs(uploads)
        monkeypatch.setattr(study_view, 'UPLOAD_FOLDER', str(uploads))
        calls = []
        monkeypatch.setattr(study_view, 'process_upload_file', lambda sid, path, wave=None, progress=None: (calls.append(path), (True, 'ok'))[1])
        csv = b'query,engine,country,lang,page,type,rank,title,url,snippet\nq,Google,DE,de,1,organic,1,t,https://e.org,s\n'
        r = auth_client.post(f'/study/{study_id}/upload_results',
                             data={'results_file': (io.BytesIO(csv), 'results.csv')}, content_type='multipart/form-data')
        assert r.status_code == 302 and '/upload_results/' in r.headers['Location']     # -> preview
        batch = os.listdir(uploads)
        assert len(batch) == 1 and len(batch[0]) == 32
        assert auth_client.get(r.headers['Location']).status_code == 200
        r = auth_client.post(f'/study/{study_id}/confirm_upload', data={'filename': batch[0], 'submit': 'Confirm'})
        assert r.status_code == 302 and len(calls) == 1 and calls[0].endswith('01_results.csv')
        assert os.listdir(uploads) == []                                              # batch removed
        # the same confirmation cannot be replayed
        auth_client.post(f'/study/{study_id}/confirm_upload', data={'filename': batch[0], 'submit': 'Confirm'})
        assert len(calls) == 1


def _storage_app(key, folder):
    path = os.path.join(os.path.dirname(__file__), '..', '..', 'rat-storage', 'storage_service.py')
    spec = importlib.util.spec_from_file_location('storage_service_sec', path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.app.config.update(API_KEY=key, STORAGE_FOLDER=str(folder))
    return mod


class TestStorage:
    def test_archived_html_is_sandboxed(self, tmp_path):
        import zipfile
        import time
        from itsdangerous import URLSafeSerializer
        mod = _storage_app('real-key', tmp_path)
        with zipfile.ZipFile(tmp_path / 'p.zip', 'w') as z:
            z.writestr('source.html', '<script>alert(1)</script>')
        ticket = URLSafeSerializer('real-key').dumps({'filename': 'p.zip', 'expires_at': int(time.time()) + 60},
                                                     salt='source-view')
        r = mod.app.test_client().get(f'/view/p.zip/html?ticket={ticket}')
        assert r.status_code == 200
        assert r.headers['Content-Security-Policy'] == 'sandbox'
        assert r.headers['X-Content-Type-Options'] == 'nosniff'

    @pytest.mark.parametrize('key', ['', 'your_api_key_here'])
    def test_placeholder_key_is_never_accepted(self, tmp_path, key):
        mod = _storage_app(key, tmp_path)
        (tmp_path / 'a.zip').write_bytes(b'x')
        c = mod.app.test_client()
        assert c.get('/download/a.zip', headers={'X-API-Key': key}).status_code == 401
        assert c.post('/delete', json={'filenames': ['a.zip']}, headers={'X-API-Key': key}).status_code == 401


@pytest.mark.parametrize('env', [{}, {'SECRET_KEY': 'fallback-key-for-dev-only'}])
def test_app_refuses_to_start_without_real_secrets(env):
    front = os.path.join(os.path.dirname(__file__), '..', '..', 'rat-frontend')
    clean = {k: v for k, v in os.environ.items() if k not in ('SECRET_KEY', 'SECURITY_PASSWORD_SALT')}
    clean.update({'SQLALCHEMY_DATABASE_URI': 'sqlite:///:memory:', 'SECURITY_PASSWORD_SALT': 'a-real-salt-value',
                  'RAT_LOG_CONSOLE_LEVEL': 'CRITICAL'}, **env)
    code = ("import dotenv; dotenv.load_dotenv = lambda *a, **k: False\n"      # ignore a local .env
            "import app")
    r = subprocess.run([sys.executable, '-c', code], cwd=front, env=clean, capture_output=True, text=True)
    assert r.returncode != 0 and 'SECRET_KEY is not set' in r.stderr
