"""
Upload of extension results in several files (app/views/study.py): files of one upload go into a batch
folder that only this session and study may read or delete; preview of all files; import file by file,
with JavaScript one file per request (nginx limits of 1 GB / 300 s per request). Each part file of the
extension export is complete in itself, so the parts of one study end up as one data set.
The recapture import takes one file per request too (app/views/recapture.py).
"""
import io
import json
import os
import zipfile

import pytest

FETCH = {'X-Requested-With': 'fetch'}
HEADER = 'query,engine,country,lang,page,type,rank,title,url,snippet,image_url,ai_full_text,source_type\n'


def part_zip(rows, files=None, with_csv=True):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        if with_csv:
            z.writestr('rat_results.csv', '﻿' + HEADER + ''.join(rows))
        for name, data in (files or {}).items():
            z.writestr(name, data)
    return buf.getvalue()


def row(page, rank, query='coffee study'):
    return f'"{query}","Google","Germany","de",{page},organic,{rank},"T{page}-{rank}","https://site{page}.org/{rank}","snippet",,,\n'


@pytest.fixture
def uploads(tmp_path, monkeypatch):
    import app.views.study as study_view
    folder = tmp_path / 'uploads'
    folder.mkdir()
    monkeypatch.setattr(study_view, 'UPLOAD_FOLDER', str(folder))
    return folder


@pytest.fixture
def fake_import(monkeypatch):
    import app.views.study as study_view
    calls = []

    def fake(study_id, path, wave=None, progress=None):
        calls.append(os.path.basename(path))
        return ('bad' not in path), ('Import complete: 10 organic' if 'bad' not in path else 'rat_results.csv not found in ZIP')
    monkeypatch.setattr(study_view, 'process_upload_file', fake)
    return calls


def _flashes(client):
    with client.session_transaction() as s:
        return [m for _, m in s.get('_flashes', [])]


def test_several_files_in_one_request(app, auth_client, study_id, uploads, fake_import):
    data = {'results_file': [(io.BytesIO(part_zip([row(1, 1)])), 'RAT_Export_s_part01.zip'),
                             (io.BytesIO(part_zip([row(2, 11)])), 'RAT_Export_s_part02.zip'),
                             (io.BytesIO(part_zip([], with_csv=False)), 'bad_part03.zip')]}
    r = auth_client.post(f'/study/{study_id}/upload_results', data=data, content_type='multipart/form-data')
    assert r.status_code == 302
    batch = os.listdir(uploads)[0]
    assert sorted(os.listdir(uploads / batch)) == ['01_RAT_Export_s_part01.zip', '02_RAT_Export_s_part02.zip', '03_bad_part03.zip']
    page = auth_client.get(r.headers['Location']).get_data(as_text=True)
    assert 'In 3 uploaded files' in page and '<strong>2</strong> organic results' in page
    assert 'bad_part03.zip: rat_results.csv not found' in page
    auth_client.post(f'/study/{study_id}/confirm_upload', data={'filename': batch})
    assert fake_import == ['01_RAT_Export_s_part01.zip', '02_RAT_Export_s_part02.zip', '03_bad_part03.zip']
    msg = ' '.join(_flashes(auth_client))
    assert '2 of 3 file(s) imported.' in msg and 'bad_part03.zip: rat_results.csv not found in ZIP' in msg
    assert os.listdir(uploads) == []


def test_one_file_per_request_with_javascript(app, auth_client, study_id, uploads, fake_import):
    r1 = auth_client.post(f'/study/{study_id}/upload_results', headers=FETCH, content_type='multipart/form-data',
                          data={'results_file': (io.BytesIO(part_zip([row(1, 1)])), 'part01.zip')}).get_json()
    assert r1['ok'] and len(r1['batch']) == 32
    r2 = auth_client.post(f'/study/{study_id}/upload_results', headers=FETCH, content_type='multipart/form-data',
                          data={'results_file': (io.BytesIO(part_zip([row(2, 11)])), 'part02.zip'), 'batch': r1['batch']}).get_json()
    assert r2['batch'] == r1['batch']                                       # same batch
    stored = sorted(os.listdir(uploads / r1['batch']))
    assert stored == ['01_part01.zip', '02_part02.zip']
    assert auth_client.get(r2['preview']).status_code == 200
    results = []
    for name in stored:
        res = auth_client.post(f'/study/{study_id}/confirm_upload', headers=FETCH,
                               data={'filename': r1['batch'], 'file': name}).get_json()
        assert res == {'ok': True, 'message': 'Import complete: 10 organic'}
        results.append({'name': name[3:], 'ok': res['ok'], 'message': res['message']})
    # a file of the batch cannot be imported twice, nothing outside the batch can be named
    for name in ('01_part01.zip', '../uploads', '..\\x'):
        res = auth_client.post(f'/study/{study_id}/confirm_upload', headers=FETCH,
                               data={'filename': r1['batch'], 'file': name}).get_json()
        assert res['ok'] is False
    end = auth_client.post(f'/study/{study_id}/confirm_upload', headers=FETCH,
                           data={'filename': r1['batch'], 'finish': '1', 'results': json.dumps(results)}).get_json()
    assert end['ok'] and end['redirect'].endswith(f'/study/{study_id}')
    assert fake_import == ['01_part01.zip', '02_part02.zip']
    assert '2 of 2 file(s) imported.' in ' '.join(_flashes(auth_client))
    assert os.listdir(uploads) == []
    with auth_client.session_transaction() as s:
        assert str(study_id) not in s.get('pending_uploads', {})


def test_foreign_batch_is_never_used(app, auth_client, study_id, uploads, fake_import):
    other = uploads / ('a' * 32)
    other.mkdir()
    (other / '01_x.zip').write_bytes(part_zip([row(1, 1)]))
    # neither previewed, imported nor deleted
    assert auth_client.get(f'/study/{study_id}/upload_results/{"a" * 32}').status_code == 302
    auth_client.post(f'/study/{study_id}/confirm_upload', data={'filename': 'a' * 32})
    res = auth_client.post(f'/study/{study_id}/confirm_upload', headers=FETCH, data={'filename': 'a' * 32, 'file': '01_x.zip'})
    assert res.status_code == 400
    assert fake_import == [] and (other / '01_x.zip').exists()
    # a new upload naming the foreign batch gets its own batch
    r = auth_client.post(f'/study/{study_id}/upload_results', headers=FETCH, content_type='multipart/form-data',
                         data={'results_file': (io.BytesIO(part_zip([row(1, 1)])), 'p.zip'), 'batch': 'a' * 32}).get_json()
    assert r['batch'] != 'a' * 32
    assert os.listdir(other) == ['01_x.zip']


def test_wrong_file_type(app, auth_client, study_id, uploads):
    r = auth_client.post(f'/study/{study_id}/upload_results', headers=FETCH, content_type='multipart/form-data',
                         data={'results_file': (io.BytesIO(b'x'), 'evil.exe')})
    assert r.status_code == 400 and 'ZIP, Excel or CSV files only' in r.get_json()['error']
    assert os.listdir(uploads) == []


def test_old_unconfirmed_batches_are_removed(app, auth_client, study_id, uploads):
    old = uploads / ('b' * 32)
    old.mkdir()
    os.utime(old, (0, 0))
    keep = uploads / 'not-a-batch'
    keep.mkdir()
    os.utime(keep, (0, 0))
    auth_client.post(f'/study/{study_id}/upload_results', content_type='multipart/form-data',
                     data={'results_file': (io.BytesIO(part_zip([row(1, 1)])), 'p.zip')})
    assert not old.exists() and keep.exists()


def test_parts_of_one_export_become_one_data_set(app, auth_client, study_id, uploads, monkeypatch):
    """Real import of two part files as the extension writes them: page 1 in part 1, page 2 in part 2."""
    import app.views.study as study_view
    from app import db
    from app.models import Query, Result, Serp
    monkeypatch.setattr(study_view, 'upload_to_storage', lambda data, name: name)
    shot = b'\xff\xd8\xff\xe0' + b'0' * 100
    p1 = part_zip([row(1, r) for r in range(1, 11)], {
        'screenshots/Google_DE_DE_coffee_study_p1.jpg': shot, 'html/Google_DE_DE_coffee_study_p1.html': '<html>p1</html>'})
    p2 = part_zip([row(2, r) for r in range(11, 21)], {
        'screenshots/Google_DE_DE_coffee_study_p2.jpg': shot, 'html/Google_DE_DE_coffee_study_p2.html': '<html>p2</html>'})
    auth_client.post(f'/study/{study_id}/upload_results', content_type='multipart/form-data',
                     data={'results_file': [(io.BytesIO(p1), 'RAT_Export_x_part01.zip'), (io.BytesIO(p2), 'RAT_Export_x_part02.zip')]})
    batch = os.listdir(uploads)[0]
    auth_client.post(f'/study/{study_id}/confirm_upload', data={'filename': batch})
    assert '2 of 2 file(s) imported.' in ' '.join(_flashes(auth_client))
    with app.app_context():
        queries = db.session.query(Query).filter_by(study_id=study_id, query='coffee study').all()
        assert len(queries) == 1                                     # the query of both parts is the same
        serps = Serp.query.filter_by(study_id=study_id, query_id=queries[0].id).order_by(Serp.page).all()
        assert [s.page for s in serps] == [1, 2] and all(s.file_path for s in serps)
        assert Result.query.filter_by(study_id=study_id, query_id=queries[0].id).count() == 20
        for model in (Result, Serp, Query):
            db.session.query(model).filter_by(study_id=study_id).delete()
        db.session.commit()


def test_recapture_one_file_per_request(app, auth_client, study_id, monkeypatch):
    import app.views.recapture as rv
    from app.utils.recapture import RecaptureError

    def fake(study, stream, upload):
        data = stream.read()
        if data == b'bad':
            raise RecaptureError('not a recapture result')
        return {'imported': 3, 'partial': 1, 'skipped': 1, 'reclassified': 0, 'reasons': {'already complete': 1}}
    monkeypatch.setattr(rv, 'import_recapture', fake)
    url = f'/study/{study_id}/recapture/import'
    ok = auth_client.post(url, headers=FETCH, content_type='multipart/form-data',
                          data={'recapture_file': (io.BytesIO(b'zip'), 'study1_file01.zip')}).get_json()
    assert ok == {'ok': True, 'stats': {'imported': 3, 'partial': 1, 'skipped': 1, 'reclassified': 0,
                                        'reasons': {'already complete': 1}}}
    bad = auth_client.post(url, headers=FETCH, content_type='multipart/form-data',
                           data={'recapture_file': (io.BytesIO(b'bad'), 'other.zip')}).get_json()
    assert bad == {'ok': False, 'error': 'not a recapture result'}
    parts = [dict(ok, name='study1_file01.zip'), dict(ok, name='study1_file02.zip'), dict(bad, name='other.zip')]
    end = auth_client.post(url, headers=FETCH, data={'summary': json.dumps(parts)}).get_json()
    assert end['ok'] and end['redirect'].endswith('/recapture')
    msg = ' '.join(_flashes(auth_client))
    assert '2 file(s): 6 page(s) imported (2 without screenshot)' in msg
    assert '2× already complete' in msg and 'Not imported: other.zip: not a recapture result' in msg
    # nonsense in the summary does not break anything
    assert auth_client.post(url, headers=FETCH, data={'summary': '{"x": 1'}).get_json()['ok'] is False


def test_pages_use_the_sequential_upload(app):
    base = os.path.join(os.path.dirname(__file__), '..', '..', 'rat-frontend', 'app', 'templates', 'studies')
    read = lambda n: open(os.path.join(base, n), encoding='utf-8').read()
    helper = read('_sequential_upload.html')
    assert "xhr.setRequestHeader('X-Requested-With', 'fetch')" in helper and 'csrf_token' in helper
    for name in ('study.html', 'preview_import.html', 'recapture.html'):
        assert '{% include "studies/_sequential_upload.html" %}' in read(name)
    assert 'multiple=True' in read('study.html')


# ---- progress of the import (the import page asks every second how many rows are done) ----

def test_the_import_reports_its_rows(app, auth_client, study_id):
    import app.views.study as study_view
    seen = []
    import tempfile
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, 'part01.zip')
        with open(path, 'wb') as f:
            f.write(part_zip([row(1, 1), row(1, 2), row(1, 3)]))
        with app.app_context():
            ok, message = study_view.process_upload_file(study_id, path, progress=lambda d, t: seen.append((d, t)))
    assert ok, message
    assert seen[0] == (0, 3) and seen[-1] == (3, 3)
    assert [d for d, _ in seen] == sorted(d for d, _ in seen)


def test_the_progress_of_a_file_can_be_asked(app, auth_client, study_id, uploads, monkeypatch):
    import app.views.study as study_view
    asked = {}

    def slow_import(sid, path, wave=None, progress=None):
        progress(0, 400)
        progress(150, 400)              # within half a second of the first call: not written
        progress(400, 400)              # the end is always written
        asked['end'] = auth_client.get(f'/study/{study_id}/import_progress?file={os.path.basename(path)}').get_json()
        return True, 'Import complete: 400 organic results imported.'
    monkeypatch.setattr(study_view, 'process_upload_file', slow_import)

    batch = auth_client.post(f'/study/{study_id}/upload_results', headers=FETCH, content_type='multipart/form-data',
                             data={'results_file': (io.BytesIO(part_zip([row(1, 1)])), 'part01.zip')}).get_json()['batch']
    stored = '01_part01.zip'
    # before the import: nothing known yet
    assert auth_client.get(f'/study/{study_id}/import_progress?file={stored}').get_json() == {'done': 0, 'total': 0}
    res = auth_client.post(f'/study/{study_id}/confirm_upload', headers=FETCH, data={'filename': batch, 'file': stored}).get_json()
    assert res['ok']
    assert asked['end'] == {'done': 400, 'total': 400}
    # the progress folder is not a file of the batch
    assert study_view._batch_files(batch) == []
    # names from the browser cannot leave the batch folder
    assert auth_client.get(f'/study/{study_id}/import_progress?file=../../etc/passwd').get_json() == {'done': 0, 'total': 0}


def test_the_progress_needs_the_batch_of_this_session(app, auth_client, study_id):
    assert auth_client.get(f'/study/{study_id}/import_progress?file=01_x.zip').get_json() == {'done': 0, 'total': 0}
    assert app.test_client().get(f'/study/{study_id}/import_progress?file=01_x.zip').status_code in (302, 401)  # not logged in


def test_the_import_page_shows_rows_for_one_file_too(app, auth_client, study_id, uploads):
    r = auth_client.post(f'/study/{study_id}/upload_results', content_type='multipart/form-data',
                         data={'results_file': (io.BytesIO(part_zip([row(1, 1)])), 'part01.zip')})
    page = auth_client.get(r.headers['Location']).get_data(as_text=True)
    assert f'/study/{study_id}/import_progress' in page
    assert 'files.length < 2' not in page          # before, only several files had a progress bar
