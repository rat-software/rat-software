"""
Fixes found in the checklist run against the local test copy (2026-11-30):
- the password reset page shows why a password was not accepted (before: the form came back empty)
- the statistics export always has the sheet "Newsletter List" ("Column Definitions" describes it)
- own data without engine / country / language: the search engine is "(own data)", not "nan_nan_nan (own data)"
- a study that assesses only result types without saved pages (AI Overviews) gets a calm note, not the warning
  "No result pages are being saved yet ... choose result types"
"""
import io
import zipfile

import openpyxl

from app import db
from app.models import Result, Study, User

from .test_assignment import make_study  # noqa: F401  (fixture)


def _admin(app):
    return User.query.filter_by(email='admin@example.com').first()


def test_the_reset_page_says_why_a_password_was_refused(app, client):
    from flask_security.recoverable import generate_reset_password_token
    with app.app_context():
        token = generate_reset_password_token(_admin(app))
    page = client.post(f'/reset/{token}', data={'password': 'short', 'password_confirm': 'short'}).get_data(as_text=True)
    assert 'Password must be at least 8 characters' in page
    assert 'is-invalid' in page and 'fs-error-msg' in page                  # red field and message, like registration
    assert 'at least 8 characters' in client.get(f'/reset/{token}').get_data(as_text=True)


def test_the_statistics_export_always_has_the_newsletter_sheet(app, auth_client):
    with app.app_context():
        admin = _admin(app)
        admin.super_admin = True
        User.query.update({User.newsletter_opt_in: False})
        db.session.commit()
    try:
        wb = openpyxl.load_workbook(io.BytesIO(auth_client.get('/admin/export-statistics').data))
        assert 'Newsletter List' in wb.sheetnames
        assert [c.value for c in wb['Newsletter List'][1]] == ['Email', 'Registered At']
    finally:
        with app.app_context():
            _admin(app).super_admin = False
            db.session.commit()


def test_own_data_without_engine_is_named_own_data(app, make_study, tmp_path):
    import app.views.study as sv
    sid = make_study(queries=0, results=0)
    header = 'query,engine,country,lang,page,type,rank,title,url,snippet,image_url,ai_full_text,source_type\n'
    path = tmp_path / 'own.csv'
    path.write_text(header + '"tee","","","",1,organic,1,"T","https://example.org/a","s",,,\n'
                    '"tee","own","","",1,organic,2,"T","https://example.org/b","s",,,\n', encoding='utf-8')
    with app.app_context():
        ok, message = sv.process_upload_file(sid, str(path))
        assert ok, message
        engines = sorted(r.engine_text for r in Result.query.filter_by(study_id=sid))
        assert engines == ['(own data)', 'own (own data)']
        Result.query.filter_by(study_id=sid).delete()
        db.session.commit()


def test_only_ai_overviews_need_no_pages_and_no_warning(app, auth_client, make_study):
    from app.models import ResultAi
    sid = make_study(queries=1, results=1, live_link_mode=False, types='ai_overview', study_mode='human')
    with app.app_context():
        study = db.session.get(Study, sid)
        study.users.append(_admin(app))
        db.session.commit()
    page = auth_client.get(f'/study/{sid}').get_data(as_text=True)
    assert 'id="pages-not-needed-note"' in page and 'need no saved pages' in page
    assert 'id="pages-wait-note"' not in page
    # nothing chosen yet: still the warning with the way out
    with app.app_context():
        db.session.get(Study, sid).assessable_result_types_text = ''
        db.session.commit()
    page = auth_client.get(f'/study/{sid}').get_data(as_text=True)
    assert 'id="pages-wait-note"' in page and 'No result pages are being saved yet' in page


def test_a_new_study_starts_without_a_scenario(app, auth_client):
    """The scenario comes from the saved study only: the browser no longer remembers it per study number (a new
    study could start with "Automatic Classification" of a deleted study with the same number)."""
    r = auth_client.post('/study/new/create/', data={'id': '0', 'name': 'Blank', 'description': ''})
    sid = int(r.location.rstrip('/').rsplit('/', 1)[1])
    page = auth_client.get(f'/study/{sid}').get_data(as_text=True)
    assert '<option value="unselected" selected disabled>' in page
    assert "localStorage.getItem('rat_study_mode_'" not in page
    assert "localStorage.setItem('rat_study_mode_'" not in page
    with app.app_context():
        assert db.session.get(Study, sid).study_mode == 'unselected'
        db.session.delete(db.session.get(Study, sid))
        db.session.commit()
