"""
Recapture of failed pages with the extension (rat-frontend/app/utils/recapture.py, views/recapture.py):
task file export, import of the extension's result ZIP and the checks on it.
"""
import io
import json
import zipfile
from datetime import datetime

import pytest

from app import db


@pytest.fixture
def failed_pages(app, study_id):
    """Study (scraping mode) with: r1 blocked, r2 shares r1's source, r3 complete, r4 failed (no source),
    one AI source with an HTML-only capture."""
    from app.models import Study, Query, Result, ResultSource, Source, ResultAi, ResultAiSource
    with app.app_context():
        study = db.session.get(Study, study_id)
        study.live_link_mode = False
        q = Query(query='kaffee', study_id=study_id)
        db.session.add(q); db.session.flush()
        blocked = Source(url='https://blocked.example/a', progress=-1, capture_method='browser', capture_status='blocked',
                         error_code='Blocked by anti-bot page (cloudflare)')
        done = Source(url='https://ok.example/', progress=1, file_path='ok.zip', capture_method='browser', capture_status='complete')
        partial = Source(url='https://ai.example/x', progress=1, file_path='p.zip', capture_method='http', capture_status='partial')
        db.session.add_all([blocked, done, partial]); db.session.flush()
        rs = []
        for pos, url, src, progress, counter in [(1, 'https://blocked.example/a', blocked, -1, 3),
                                                 (2, 'https://blocked.example/a', blocked, -1, 3),
                                                 (3, 'https://ok.example/', done, 1, 1),
                                                 (4, 'https://down.example/', None, -1, 3)]:
            r = Result(study_id=study_id, query_id=q.id, position=pos, url=url)
            db.session.add(r); db.session.flush()
            rs.append(r)
            db.session.add(ResultSource(result_id=r.id, source_id=src.id if src else None, progress=progress, counter=counter))
        ra = ResultAi(study_id=study_id, query_id=q.id)
        db.session.add(ra); db.session.flush()
        ras = ResultAiSource(study_id=study_id, query_id=q.id, result_ai_id=ra.id, url='https://ai.example/x', position=1,
                             source_id=partial.id, progress=1, counter=1)
        db.session.add(ras)
        db.session.commit()
        ids = {'results': [r.id for r in rs], 'ai_source': ras.id, 'blocked_source': blocked.id}
    yield ids
    with app.app_context():
        from app.models import ResultAiSource as RAS, ResultAi as RA, ResultSource as RS, Result as R, Source as S, Query as Q
        for model in (RAS, RA, RS):
            db.session.query(model).delete()
        db.session.query(R).filter(R.study_id == study_id).delete()
        db.session.query(S).delete()
        db.session.query(Q).filter(Q.study_id == study_id).delete()   # Query.query is a column, not the ORM query
        db.session.commit()


def _result_zip(study_id, entries, extra=None):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        items = []
        for key, status, files in entries:
            folder = key.replace(':', '_')
            items.append({'key': key, 'url': 'x', 'folder': folder, 'status': status,
                          'captured_at': '2026-11-15T12:00:00Z', 'waited_for_check': key.endswith(':1')})
            for name, data in files.items():
                z.writestr(f'items/{folder}/{name}', data)
        manifest = {'format': 'rat-recapture-result', 'version': 1, 'study_id': study_id, 'items': items}
        manifest.update(extra or {})
        z.writestr('manifest.json', json.dumps(manifest))
    buf.seek(0)
    return buf


@pytest.fixture
def stored(monkeypatch):
    """Files 'uploaded' to the storage service."""
    import app.views.study as study_view
    files = {}

    def fake_upload(data, name):
        files[name] = data
        return name
    monkeypatch.setattr(study_view, 'upload_to_storage', fake_upload)
    return files


class TestTaskFile:
    def test_lists_pages_without_complete_capture(self, app, study_id, failed_pages):
        from app.utils.recapture import recapture_items
        with app.app_context():
            items = recapture_items(study_id)
        r1, r2, r3, r4 = failed_pages['results']
        assert [(i['key'], i['reason']) for i in items] == [
            (f'result:{r1}', 'blocked'), (f'result:{r2}', 'blocked'), (f'result:{r4}', 'failed'),
            (f"ai_source:{failed_pages['ai_source']}", 'partial')]

    def test_download_contains_ids_and_urls_only(self, auth_client, study_id, failed_pages):
        r = auth_client.get(f'/study/{study_id}/recapture/tasks/1')
        assert r.status_code == 200 and 'attachment' in r.headers['Content-Disposition']
        data = json.loads(r.data)
        assert data['format'] == 'rat-recapture-tasks' and data['study_id'] == study_id and len(data['items']) == 4
        assert set(data['items'][0]) == {'key', 'url', 'reason'}

    def test_page_shows_counts(self, auth_client, study_id, failed_pages):
        page = auth_client.get(f'/study/{study_id}/recapture').data
        assert b'4</strong> page(s)' in page and b'Task file 1' in page

    def test_other_researchers_cannot_get_the_file(self, app, study_id, failed_pages):
        from .test_routes_access import _ensure_user, _login
        with app.app_context():
            _ensure_user('other@example.com')
        other = _login(app, 'other@example.com')
        assert other.get(f'/study/{study_id}/recapture/tasks/1').status_code == 403


class TestImport:
    def _post(self, client, study_id, buf):
        return client.post(f'/study/{study_id}/recapture/import', data={'recapture_file': (buf, 'r.zip')},
                           content_type='multipart/form-data', follow_redirects=True)

    def test_import_attaches_captures(self, app, auth_client, study_id, failed_pages, stored):
        from app.models import Source, ResultSource, ResultAiSource
        r1, r2, r3, r4 = failed_pages['results']
        buf = _result_zip(study_id, [
            (f'result:{r1}', 'captured', {'source.html': '<html>page a</html>', 'screenshot.jpg': b'\xff\xd8jpg'}),
            (f'result:{r4}', 'captured', {'source.html': '<html>page d</html>'}),            # HTML only
            (f'result:{r3}', 'captured', {'source.html': '<html>x</html>'}),                 # already complete
            (f"ai_source:{failed_pages['ai_source']}", 'skipped', {}),
        ])
        page = self._post(auth_client, study_id, buf).data
        assert b'2 page(s) imported (1 without screenshot)' in page
        assert b'2 skipped' in page
        with app.app_context():
            links = {l.result_id: l for l in ResultSource.query.all()}
            src = db.session.get(Source, failed_pages['blocked_source'])
            assert src.progress == 1 and src.capture_method == 'extension' and src.capture_status == 'complete'
            assert 'RAT extension' in src.error_code and 'cloudflare' in src.error_code   # earlier reason kept
            assert links[r1].progress == 1 and links[r2].progress == 1                   # shared source: both done
            assert links[r2].source_id == src.id
            new = db.session.get(Source, links[r4].source_id)
            assert new.capture_status == 'partial' and new.url == 'https://down.example/'
            ras = db.session.get(ResultAiSource, failed_pages['ai_source'])
            assert ras.source.capture_status == 'partial'                                # skipped: unchanged
        assert len(stored) == 2
        with zipfile.ZipFile(io.BytesIO(next(iter(stored.values())))) as z:
            assert sorted(z.namelist()) in (['screenshot.jpg', 'source.html'], ['source.html'])

    @pytest.mark.parametrize('case,message', [
        ('other study', b'belongs to study'),
        ('no manifest', b'no manifest.json'),
        ('not zip', b'not a ZIP file'),
        ('wrong format', b'not a recapture result'),
    ])
    def test_unusable_files_are_rejected(self, auth_client, study_id, failed_pages, stored, case, message):
        r1 = failed_pages['results'][0]
        entries = [(f'result:{r1}', 'captured', {'source.html': '<html>a</html>'})]
        if case == 'other study':
            buf = _result_zip(study_id + 1000, entries)
        elif case == 'wrong format':
            buf = _result_zip(study_id, entries, extra={'format': 'something-else'})
        elif case == 'not zip':
            buf = io.BytesIO(b'plain text')
        else:
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, 'w') as z:
                z.writestr('items/x/source.html', 'a')
            buf.seek(0)
        assert message in self._post(auth_client, study_id, buf).data
        assert stored == {}

    def test_entries_outside_the_study_or_with_odd_folders_are_skipped(self, auth_client, study_id, failed_pages, stored):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w') as z:
            z.writestr('manifest.json', json.dumps({'format': 'rat-recapture-result', 'study_id': study_id, 'items': [
                {'key': 'result:999999', 'folder': 'result_999999', 'status': 'captured'},
                {'key': f"result:{failed_pages['results'][0]}", 'folder': '../../etc', 'status': 'captured'},
            ]}))
            z.writestr('items/result_999999/source.html', 'x')
        buf.seek(0)
        page = self._post(auth_client, study_id, buf).data
        assert b'0 page(s) imported' in page and stored == {}
