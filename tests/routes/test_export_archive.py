"""
Optional archive in the report export (rat-frontend/app/utils/study_archive.py): screenshots and
source code of SERP pages and result pages, unpacked into folders with an index.
"""
import csv
import io
import zipfile
from datetime import datetime

import pandas as pd
import pytest

from app import app as flask_app, db
from app.utils import study_archive
from app.utils.study_archive import StorageReader, storage_download_url, write_archive, count_archive_files


def _page_zip(html='<html>x</html>'):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr('source.html', html)
        z.writestr('screenshot.jpg', b'\xff\xd8')
    return buf.getvalue()


@pytest.fixture
def study_with_pages(app, study_id):
    """Two results sharing one stored source, one result not scraped, one SERP page, one AI source."""
    from app.models import Serp, Result, Source, ResultSource, Query, ResultAi, ResultAiSource
    with app.app_context():
        q = Query(query='kaffee', study_id=study_id)
        db.session.add(q); db.session.flush()
        serp = Serp(study_id=study_id, query_id=q.id, page=1, engine_text='Google', file_path='serp_1.zip',
                    created_at=datetime.now())
        src = Source(url='https://www.example.org/a', file_path='src_1.zip', progress=1)
        lost = Source(url='https://lost.org/', file_path='src_lost.zip', progress=1)
        db.session.add_all([serp, src, lost]); db.session.flush()
        r1 = Result(study_id=study_id, query_id=q.id, position=1, url='https://www.example.org/a', engine_text='Google')
        r2 = Result(study_id=study_id, query_id=q.id, position=2, url='https://www.example.org/a?x', engine_text='Google')
        r3 = Result(study_id=study_id, query_id=q.id, position=3, url='https://none.org/', engine_text='Google')
        db.session.add_all([r1, r2, r3]); db.session.flush()
        db.session.add_all([ResultSource(result_id=r1.id, source_id=src.id, progress=1),
                            ResultSource(result_id=r2.id, source_id=src.id, progress=1)])
        ra = ResultAi(study_id=study_id, query_id=q.id, engine_text='Google')
        db.session.add(ra); db.session.flush()
        db.session.add(ResultAiSource(study_id=study_id, query_id=q.id, result_ai_id=ra.id, url='https://lost.org/',
                                      position=1, source_id=lost.id, engine_text='Google'))
        db.session.commit()
        yield study_id
        for model in (ResultAiSource, ResultAi, ResultSource):
            model.query.filter(model.id.isnot(None)).delete()
        for obj in (r1, r2, r3, serp, src, lost, q):
            db.session.delete(db.session.merge(obj))
        db.session.commit()


class FakeReader:
    files = {'serp_1.zip': _page_zip('<html>serp</html>'), 'src_1.zip': _page_zip('<html>page</html>')}

    def read(self, name):
        return self.files.get(name)


def test_archive_folders_and_index(app, study_with_pages):
    with app.app_context():
        assert count_archive_files(study_with_pages) == 3       # SERP + two stored sources
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w') as z:
            written, missing = write_archive(z, study_with_pages, reader=FakeReader())
        assert (written, missing) == (2, 1)
    with zipfile.ZipFile(buf) as z:
        names = z.namelist()
        index = list(csv.DictReader(io.StringIO(z.read('archive/index.csv').decode('utf-8-sig'))))
        assert z.read('archive/serps/Google/kaffee_p1_' + index[0]['ID'] + '/source.html') == b'<html>serp</html>'
    results = [r for r in index if r['Type'] == 'Search Result']
    assert results[0]['Folder'] == results[1]['Folder']             # shared source is stored once
    assert results[0]['Folder'].startswith('sources/') and results[0]['Folder'].endswith('_example.org')
    assert sum(1 for n in names if n.endswith('_example.org/source.html')) == 1
    assert results[2]['Status'] == 'not scraped' and results[2]['Folder'] == ''
    ai = [r for r in index if r['Type'] == 'AI Source'][0]
    assert ai['Status'] == 'file missing in storage'
    jpg = next(i for i in zipfile.ZipFile(buf).infolist() if i.filename.endswith('.jpg'))
    assert jpg.compress_type == zipfile.ZIP_STORED                 # images are not compressed again


def test_storage_reader_prefers_local_folder(tmp_path, monkeypatch):
    (tmp_path / 'a.zip').write_bytes(b'local')
    monkeypatch.setitem(flask_app.config, 'STORAGE_FOLDER', str(tmp_path))
    monkeypatch.setitem(flask_app.config, 'STORAGE_BASE_URL', '')
    reader = StorageReader()
    assert reader.read('a.zip') == b'local'
    assert reader.read('../a.zip') == b'local'          # only the file name counts
    assert reader.read('missing.zip') is None


def test_storage_reader_downloads_with_api_key(monkeypatch):
    monkeypatch.setitem(flask_app.config, 'STORAGE_FOLDER', '')
    monkeypatch.setitem(flask_app.config, 'STORAGE_BASE_URL', 'https://rat.example.org')
    monkeypatch.setitem(flask_app.config, 'API_UPLOAD_KEY', 'k')
    calls = []

    class Resp:
        status_code, content = 200, b'remote'

        def raise_for_status(self):
            pass

    class Session:
        def get(self, url, headers, timeout):
            calls.append((url, headers))
            return Resp()
    monkeypatch.setattr(study_archive.requests, 'Session', Session)
    assert StorageReader().read('a.zip') == b'remote'
    assert calls == [('https://rat.example.org/storage/download/a.zip', {'X-API-Key': 'k'})]


@pytest.mark.parametrize('base,expected', [
    ('http://localhost:5001', 'http://127.0.0.1:5001/download/a.zip'),
    ('https://rat.example.org', 'https://rat.example.org/storage/download/a.zip'),
    ('https://rat.example.org/storage/', 'https://rat.example.org/storage/download/a.zip'),
    ('', None),
])
def test_download_url_follows_the_upload_rule(monkeypatch, base, expected):
    monkeypatch.setitem(flask_app.config, 'STORAGE_BASE_URL', base)
    assert storage_download_url('a.zip') == expected


def test_archive_is_optional(app, auth_client, study_with_pages, tmp_path):
    from app.models import ExportJob
    import export_worker
    app.config['EXPORT_FOLDER'] = str(tmp_path)
    page = auth_client.get(f'/{study_with_pages}/export').data
    assert b'name="archive"' in page and b'checked' not in page.split(b'name="archive"')[1][:60]
    auth_client.post(f'/{study_with_pages}/export', data={'sheets': ['study_metadata']})
    export_worker.work(once=True)
    with app.app_context():
        job = ExportJob.query.filter_by(study_id=study_with_pages).one()
        assert job.include_archive is False
        with zipfile.ZipFile(tmp_path / job.file_name) as z:
            assert not any(n.startswith('archive/') for n in z.namelist())
        db.session.delete(job)
        db.session.commit()


def test_archive_when_selected(app, auth_client, study_with_pages, tmp_path, monkeypatch):
    from app.models import ExportJob
    import export_worker
    monkeypatch.setattr(study_archive, 'StorageReader', FakeReader)
    app.config['EXPORT_FOLDER'] = str(tmp_path)
    auth_client.post(f'/{study_with_pages}/export', data={'sheets': ['study_metadata'], 'archive': '1'})
    export_worker.work(once=True)
    with app.app_context():
        job = ExportJob.query.filter_by(study_id=study_with_pages).one()
        assert job.include_archive is True and job.status == 'done'
        with zipfile.ZipFile(tmp_path / job.file_name) as z:
            assert 'archive/index.csv' in z.namelist()
        db.session.delete(job)
        db.session.commit()


def test_capture_method_and_status_are_exported(app, study_with_pages):
    from app.models import Source
    from app.models import Study
    from app.views.export import StudyReport
    with app.app_context():
        src = Source.query.filter_by(file_path='src_1.zip').one()
        src.capture_method, src.capture_status = 'http', 'partial'
        db.session.commit()
        report = StudyReport(db.session.get(Study, study_with_pages))
        results = report.search_results()
        ai = report.ai_sources()
    # followed by the version of the saved page (desktop / mobile)
    assert results.columns[-3:].tolist() == ['Capture Method', 'Capture Status', 'Page Version']
    by_position = results.set_index('Position')
    assert by_position.loc[1, 'Capture Status'] == 'partial' and by_position.loc[2, 'Capture Method'] == 'http'
    assert pd.isna(by_position.loc[3, 'Capture Status'])           # not scraped
    assert ai.columns[-3:].tolist() == ['Capture Method', 'Capture Status', 'Page Version']


def test_page_saved_at_is_exported(app, study_with_pages):
    """When RAT saved each page, next to the upload time (repeated studies: every wave has pages of its own time)."""
    from app.models import Source, Study
    from app.views.export import StudyReport
    saved = datetime(2026, 12, 8, 10, 30)
    with app.app_context():
        for src in Source.query.filter(Source.file_path.in_(['src_1.zip', 'src_lost.zip'])).all():
            src.created_at = saved
        db.session.commit()
        report = StudyReport(db.session.get(Study, study_with_pages))
        results, ai = report.search_results(), report.ai_sources()
    cols = results.columns.tolist()
    assert cols.index('Page Saved At') == cols.index('Timestamp') + 1
    by_position = results.set_index('Position')
    as_time = pd.Timestamp                         # SQLite (tests) gives text for raw SQL, PostgreSQL a datetime
    assert as_time(by_position.loc[1, 'Page Saved At']) == saved and as_time(by_position.loc[2, 'Page Saved At']) == saved
    assert pd.isna(by_position.loc[3, 'Page Saved At'])            # not saved
    assert [as_time(v) for v in ai['Page Saved At']] == [saved]


def test_codebook_says_what_the_times_mean():
    from app.utils.methods_record import codebook_rows
    rows = {(s, c): m for s, c, m in codebook_rows({'Search Results': ['Timestamp', 'Page Saved At'],
                                                     'Assessments': ['Timestamp', 'Page Shown']})}
    assert rows[('Search Results', 'Timestamp')].startswith('When the result was uploaded')
    assert rows[('Assessments', 'Timestamp')] == 'Time of the answer.'
    assert 'after the upload' in rows[('Search Results', 'Page Saved At')]
    assert 'at the time of the search' not in rows[('Assessments', 'Page Shown')]


def test_assessment_template_never_shows_html_only_captures(app):
    # participants assess screenshots only: a page saved as HTML only counts as not saved (link to the live page)
    source = app.jinja_env.loader.get_source(app.jinja_env, 'assessments/assessment.html')[0]
    app.jinja_env.get_template('assessments/assessment.html')     # compiles
    assert "source.progress != 1 or source.capture_status == 'partial'" in source
    assert "source.progress == 1 and source.capture_status not in ('partial', 'expired')" in source
    assert "get_storage_url(source.file_path, 'html') }}\" sandbox" not in source and '<iframe' not in source
