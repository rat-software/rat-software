"""
Flask Route-Tests für rat-frontend.

Testet HTTP-Verhalten der Routen: Auth-Guards, CRUD, Status-Codes.
Benötigt keinen echten PostgreSQL-Server — läuft auf SQLite In-Memory.
"""
import pytest
from app import db


# ─────────────────────────────────────────────────────────────────────────────
# Unauthentifizierte Zugriffsversuche
# ─────────────────────────────────────────────────────────────────────────────

class TestUnauthenticatedRedirects:
    """Alle geschützten Routen leiten unauthentifizierte Requests zum Login um."""

    def test_root_redirects(self, client):
        r = client.get('/', follow_redirects=False)
        assert r.status_code == 302

    def test_dashboard_redirects_to_login(self, client):
        r = client.get('/dashboard', follow_redirects=False)
        assert r.status_code == 302
        assert 'login' in r.location

    def test_studies_redirects_to_login(self, client):
        r = client.get('/studies', follow_redirects=False)
        assert r.status_code == 302
        assert 'login' in r.location

    def test_study_new_redirects_to_login(self, client):
        r = client.get('/study/new', follow_redirects=False)
        assert r.status_code == 302
        assert 'login' in r.location

    def test_study_detail_redirects_to_login(self, client):
        r = client.get('/study/1', follow_redirects=False)
        assert r.status_code == 302
        assert 'login' in r.location

    def test_study_edit_redirects_to_login(self, client):
        r = client.get('/study/1/edit', follow_redirects=False)
        assert r.status_code == 302

    def test_study_delete_redirects_to_login(self, client):
        r = client.get('/study/1/delete', follow_redirects=False)
        assert r.status_code == 302

    def test_study_questions_redirects_to_login(self, client):
        r = client.get('/study/1/questions', follow_redirects=False)
        assert r.status_code == 302

    def test_study_queries_redirects_to_login(self, client):
        r = client.get('/study/1/queries', follow_redirects=False)
        assert r.status_code == 302


# ─────────────────────────────────────────────────────────────────────────────
# Öffentliche Seiten
# ─────────────────────────────────────────────────────────────────────────────

class TestPublicRoutes:
    def test_contact_page_accessible_without_login(self, client):
        r = client.get('/contact')
        assert r.status_code == 200

    def test_contact_page_contains_form(self, client):
        r = client.get('/contact')
        assert b'form' in r.data.lower()

    def test_root_unauthenticated_lands_on_login(self, client):
        r = client.get('/', follow_redirects=True)
        assert r.status_code == 200
        assert b'login' in r.data.lower()


# ─────────────────────────────────────────────────────────────────────────────
# Eingeloggt: Dashboard & Navigation
# ─────────────────────────────────────────────────────────────────────────────

class TestAuthenticatedNavigation:
    def test_dashboard_returns_200(self, auth_client):
        r = auth_client.get('/dashboard')
        assert r.status_code == 200

    def test_root_authenticated_redirects_to_dashboard(self, auth_client):
        r = auth_client.get('/', follow_redirects=False)
        assert r.status_code == 302
        assert 'dashboard' in r.location

    def test_studies_list_is_forbidden_without_super_admin(self, auth_client):
        # The list of all studies is reserved for super admins (see test_routes_access.py).
        r = auth_client.get('/studies')
        assert r.status_code == 403

    def test_new_study_form_returns_200(self, auth_client):
        r = auth_client.get('/study/new')
        assert r.status_code == 200

    def test_new_study_form_contains_name_field(self, auth_client):
        r = auth_client.get('/study/new')
        assert b'name' in r.data.lower()


# ─────────────────────────────────────────────────────────────────────────────
# Eingeloggt: Studie erstellen
# ─────────────────────────────────────────────────────────────────────────────

class TestStudyCreate:
    def test_create_study_redirects_to_study_detail(self, auth_client):
        r = auth_client.post('/study/new/create/', data={
            'name': 'Created In Test',
            'description': '',
            'id': '0',
        }, follow_redirects=False)
        assert r.status_code == 302
        assert '/study/' in r.location

    def test_create_study_with_description(self, auth_client):
        r = auth_client.post('/study/new/create/', data={
            'name': 'With Description',
            'description': 'Some text',
            'id': '0',
        }, follow_redirects=False)
        assert r.status_code == 302

    def test_create_study_new_page_is_accessible_after_creation(self, auth_client):
        # Formular-GET nach einem POST-Redirect ist weiterhin zugänglich
        auth_client.post('/study/new/create/', data={'name': 'X', 'id': '0'})
        r = auth_client.get('/study/new')
        assert r.status_code == 200


# ─────────────────────────────────────────────────────────────────────────────
# Eingeloggt: Studie lesen & bearbeiten
# ─────────────────────────────────────────────────────────────────────────────

class TestStudyDetail:
    def test_study_detail_returns_200(self, auth_client, study_id):
        r = auth_client.get(f'/study/{study_id}')
        assert r.status_code == 200

    def test_study_detail_contains_study_name(self, auth_client, study_id):
        r = auth_client.get(f'/study/{study_id}')
        assert b'Route Test Study' in r.data

    def test_study_detail_404_for_nonexistent(self, auth_client):
        r = auth_client.get('/study/99999')
        assert r.status_code == 404

    def test_edit_study_form_returns_200(self, auth_client, study_id):
        r = auth_client.get(f'/study/{study_id}/edit')
        assert r.status_code == 200

    def test_edit_study_form_contains_study_name(self, auth_client, study_id):
        r = auth_client.get(f'/study/{study_id}/edit')
        assert b'Route Test Study' in r.data

    def test_update_study_name_redirects(self, auth_client, study_id):
        r = auth_client.post('/study/new/create/', data={
            'name': 'Updated Name',
            'description': '',
            'id': str(study_id),
        }, follow_redirects=False)
        assert r.status_code == 302
        assert f'/study/{study_id}' in r.location

    def test_update_study_name_is_persisted(self, auth_client, study_id):
        auth_client.post('/study/new/create/', data={
            'name': 'Persisted Name',
            'description': '',
            'id': str(study_id),
        })
        r = auth_client.get(f'/study/{study_id}')
        assert b'Persisted Name' in r.data


# ─────────────────────────────────────────────────────────────────────────────
# Eingeloggt: Fragen & Queries
# ─────────────────────────────────────────────────────────────────────────────

class TestStudySubpages:
    def test_questions_page_returns_200(self, auth_client, study_id):
        r = auth_client.get(f'/study/{study_id}/questions')
        assert r.status_code == 200

    def test_queries_page_returns_200(self, auth_client, study_id):
        r = auth_client.get(f'/study/{study_id}/queries')
        assert r.status_code == 200

    def test_delete_study_get_shows_confirmation(self, auth_client, study_id):
        r = auth_client.get(f'/study/{study_id}/delete')
        assert r.status_code == 200


# ─────────────────────────────────────────────────────────────────────────────
# Eingeloggt: Studie löschen
# ─────────────────────────────────────────────────────────────────────────────

class TestStudyDelete:
    def test_delete_study_post_redirects(self, auth_client, app):
        from app.models import Study, User
        from datetime import datetime

        with app.app_context():
            user = User.query.filter_by(email='admin@example.com').first()
            s = Study(name='To Delete', status=0, result_count=10,
                      created_at=datetime.now(), live_link_mode=True, visible=True)
            s.users.append(user)
            db.session.add(s)
            db.session.commit()
            sid = s.id

        r = auth_client.post(f'/study/{sid}/delete', data={'submit': 'Confirm'}, follow_redirects=False)
        assert r.status_code == 302

    def test_deleted_study_returns_404(self, auth_client, app):
        from app.models import Study, User
        from datetime import datetime

        with app.app_context():
            user = User.query.filter_by(email='admin@example.com').first()
            s = Study(name='Also Delete', status=0, result_count=10,
                      created_at=datetime.now(), live_link_mode=True, visible=True)
            s.users.append(user)
            db.session.add(s)
            db.session.commit()
            sid = s.id
            db.session.delete(s)
            db.session.commit()

        r = auth_client.get(f'/study/{sid}')
        assert r.status_code == 404


class TestLoginTrackingDoesNotBlockLogin:
    """A failing analytics insert (e.g. missing table) must not break the login."""

    def test_login_succeeds_when_event_cannot_be_stored(self, app, client, monkeypatch):
        from app import db as _db
        original_commit = _db.session.commit
        calls = {'n': 0}

        def failing_first_commit():
            calls['n'] += 1
            if calls['n'] == 1:
                raise RuntimeError('relation "analytics_event" does not exist')
            return original_commit()

        monkeypatch.setattr(_db.session, 'commit', failing_first_commit)
        r = client.post('/login', data={'email': 'admin@example.com', 'password': 'Test1234!'},
                        follow_redirects=False)
        monkeypatch.setattr(_db.session, 'commit', original_commit)
        assert calls['n'] >= 1
        assert r.status_code == 302


class TestSchemaCheckCommand:
    """flask schema-check compares the database with models.py."""

    def test_reports_match_for_complete_schema(self, app):
        result = app.test_cli_runner().invoke(args=['schema-check'])
        assert result.exit_code == 0
        assert 'matches app/models.py' in result.output

    def test_reports_missing_table_without_changing_anything(self, app):
        from app import db as _db
        from sqlalchemy import inspect, text
        with app.app_context():
            _db.session.execute(text('DROP TABLE analytics_event'))
            _db.session.commit()
        try:
            result = app.test_cli_runner().invoke(args=['schema-check'])
            assert 'missing table:  analytics_event' in result.output
            with app.app_context():
                assert 'analytics_event' not in inspect(_db.engine).get_table_names()
        finally:
            with app.app_context():
                _db.metadata.tables['analytics_event'].create(bind=_db.engine, checkfirst=True)


def test_migration_chain_is_linear():
    """Every migration file has a unique revision and the chain has exactly one head."""
    import importlib.util, os
    vdir = os.path.join(os.path.dirname(__file__), '..', '..', 'rat-frontend', 'migrations', 'versions')
    revs = {}
    for f in sorted(os.listdir(vdir)):
        if f.endswith('.py'):
            spec = importlib.util.spec_from_file_location(f[:-3], os.path.join(vdir, f))
            m = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(m)
            assert m.revision not in revs, f'duplicate revision {m.revision}'
            revs[m.revision] = m.down_revision
    heads = set(revs) - set(revs.values())
    assert len(heads) == 1, f'expected one head, got {heads}'
    assert list(revs.values()).count(None) == 1, 'expected exactly one base revision'


class TestBrowserExtensionVersion:
    """The interface shows the version of the ZIP users download, and that ZIP is current."""

    def test_dashboard_shows_version_of_offered_zip(self, auth_client):
        import json, os, zipfile
        static_zip = os.path.join(os.path.dirname(__file__), '..', '..', 'rat-frontend', 'app', 'static',
                                  'rat-extension.zip')
        with zipfile.ZipFile(static_zip) as z:
            version = json.loads(z.read('manifest.json'))['version']
        page = auth_client.get('/dashboard').data.decode()
        assert f'Current Version: <strong>{version}</strong>' in page

    def test_offered_zip_matches_extension_source(self):
        import json, os, zipfile
        root = os.path.join(os.path.dirname(__file__), '..', '..')
        with open(os.path.join(root, 'rat-extension', 'manifest.json'), encoding='utf-8') as f:
            source_version = json.load(f)['version']
        with zipfile.ZipFile(os.path.join(root, 'rat-frontend', 'app', 'static', 'rat-extension.zip')) as z:
            zip_version = json.loads(z.read('manifest.json'))['version']
        assert zip_version == source_version, (
            f'rat-frontend/app/static/rat-extension.zip is version {zip_version}, '
            f'rat-extension/manifest.json is {source_version}: copy rat-extension/rat-extension.zip over it')
