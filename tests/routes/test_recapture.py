"""
Recapture of failed pages with the extension (rat-frontend/app/utils/recapture.py, views/recapture.py):
task file export, import of the extension's result ZIP and the checks on it.
"""
import io
import json
import zipfile
from datetime import datetime

import pytest

from .test_assignment import make_study  # noqa: F401  (fixture)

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


JPEG = bytes([0xFF, 0xD8, 0xFF])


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

    def _post_many(self, client, study_id, files):
        return client.post(f'/study/{study_id}/recapture/import', data={'recapture_file': files},
                           content_type='multipart/form-data', follow_redirects=True)

    def test_several_files_in_one_upload(self, app, auth_client, study_id, failed_pages, stored):
        r1, r2, r3, r4 = failed_pages['results']
        file1 = _result_zip(study_id, [(f'result:{r1}', 'captured', {'source.html': '<html>a</html>',
                                                                       'screenshot.jpg': JPEG})])
        file2 = _result_zip(study_id, [(f'result:{r4}', 'captured', {'source.html': '<html>d</html>',
                                                                       'screenshot.jpg': JPEG}),
                                       (f"ai_source:{failed_pages['ai_source']}", 'skipped', {})])
        again = _result_zip(study_id, [(f'result:{r1}', 'captured', {'source.html': '<html>a</html>',
                                                                       'screenshot.jpg': JPEG})])  # uploaded twice
        page = self._post_many(auth_client, study_id, [(file2, 'study_file02.zip'), (file1, 'study_file01.zip'),
                                                       (again, 'study_file01 (1).zip')]).get_data(as_text=True)
        assert '3 file(s): 2 page(s) imported' in page
        assert '2 skipped' in page and 'already captured' in page
        assert len(stored) == 2

    def test_html_only_page_can_be_completed_by_a_later_file(self, app, auth_client, study_id, failed_pages, stored):
        from app.models import ResultSource, Source
        r4 = failed_pages['results'][3]
        html_only = _result_zip(study_id, [(f'result:{r4}', 'captured', {'source.html': '<html>d</html>'})])
        full = _result_zip(study_id, [(f'result:{r4}', 'captured', {'source.html': '<html>d</html>', 'screenshot.jpg': JPEG})])
        page = self._post_many(auth_client, study_id, [(html_only, 'a.zip'), (full, 'b.zip')]).get_data(as_text=True)
        assert '2 file(s): 2 page(s) imported (1 without screenshot)' in page
        with app.app_context():
            link = ResultSource.query.filter_by(result_id=r4).first()
            assert db.session.get(Source, link.source_id).capture_status == 'complete'

    def test_a_bad_file_does_not_stop_the_others(self, app, auth_client, study_id, failed_pages, stored):
        r1 = failed_pages['results'][0]
        good = _result_zip(study_id, [(f'result:{r1}', 'captured', {'source.html': '<html>a</html>'})])
        other = _result_zip(study_id + 1000, [(f'result:{r1}', 'captured', {'source.html': '<html>a</html>'})])
        page = self._post_many(auth_client, study_id, [(good, 'a.zip'), (other, 'b.zip')]).get_data(as_text=True)
        assert '1 file(s): 1 page(s) imported' in page
        assert 'Not imported: b.zip: This file belongs to study' in page


def test_import_recomputes_classifications_of_the_recaptured_pages(app, auth_client, study_id, failed_pages, stored):
    from app.models import Classifier, ClassifierResult, ClassifierIndicator
    r1, r2, r3, _ = failed_pages['results']
    with app.app_context():
        clf = Classifier(name='seo_score_test', display_name='SEO')
        db.session.add(clf); db.session.flush()
        db.session.add_all([ClassifierResult(classifier_id=clf.id, result_id=r1, value='source_failed'),
                            ClassifierResult(classifier_id=clf.id, result_id=r2, value='source_failed'),
                            ClassifierResult(classifier_id=clf.id, result_id=r3, value='probably_optimized'),
                            ClassifierIndicator(classifier_id=clf.id, result_id=r1, indicator='x', value='1')])
        db.session.commit()
        clf_id = clf.id
    buf = _result_zip(study_id, [(f'result:{r1}', 'captured', {'source.html': '<html>a</html>', 'screenshot.jpg': JPEG})])
    page = auth_client.post(f'/study/{study_id}/recapture/import', data={'recapture_file': (buf, 'r.zip')},
                            content_type='multipart/form-data', follow_redirects=True).data
    assert b'2 earlier classifier result(s) of these pages are recomputed' in page
    with app.app_context():
        left = {(c.result_id, c.value) for c in db.session.query(ClassifierResult).filter_by(classifier_id=clf_id)}
        assert left == {(r3, 'probably_optimized')}                      # r1 and r2 share the recaptured source
        assert db.session.query(ClassifierIndicator).filter_by(classifier_id=clf_id).count() == 0
        db.session.query(ClassifierResult).filter_by(classifier_id=clf_id).delete()
        db.session.delete(db.session.get(Classifier, clf_id))
        db.session.commit()


def test_reclassify_command_removes_only_older_versions(app, study_id, failed_pages):
    from app.models import Classifier, ClassifierResult, ClassifierIndicator
    r1, r2, r3, _ = failed_pages['results']
    with app.app_context():
        clf = Classifier(name='seo_score_cli', display_name='SEO')
        db.session.add(clf); db.session.flush()
        db.session.add_all([
            ClassifierResult(classifier_id=clf.id, result_id=r1, value='a'),                       # NULL = version 1
            ClassifierResult(classifier_id=clf.id, result_id=r2, value='b', version='1', study_id=study_id),
            ClassifierResult(classifier_id=clf.id, result_id=r3, value='c', version='2'),
            ClassifierIndicator(classifier_id=clf.id, result_id=r1, indicator='i', value='1'),
            ClassifierIndicator(classifier_id=clf.id, result_id=r3, indicator='i', value='1')])
        db.session.commit()
        clf_id = clf.id
    out = app.test_cli_runner().invoke(args=['reclassify', str(study_id), '--classifier', 'seo_score_cli',
                                             '--older-than', '2', '--yes'])
    assert 'Removed 2 classifier result(s)' in out.output, out.output
    with app.app_context():
        assert [c.result_id for c in db.session.query(ClassifierResult).filter_by(classifier_id=clf_id)] == [r3]
        assert [i.result_id for i in db.session.query(ClassifierIndicator).filter_by(classifier_id=clf_id)] == [r3]
        db.session.query(ClassifierIndicator).filter_by(classifier_id=clf_id).delete()
        db.session.query(ClassifierResult).filter_by(classifier_id=clf_id).delete()
        db.session.delete(db.session.get(Classifier, clf_id))
        db.session.commit()


def test_html_only_pages_count_as_not_saved_for_the_assessment(app, auth_client, study_id, failed_pages):
    # local test 2026-12-04, study 29: 27 pages were saved as HTML only. Participants assess screenshots only (the
    # stored HTML loses layout and pictures): the study page counts them with the pages that could not be saved
    from app.models import Study
    with app.app_context():
        db.session.get(Study, study_id).assessable_result_types_text = 'organic,ai_source'
        db.session.commit()
    data = auth_client.get(f'/study/{study_id}/progress').get_json()
    assert data['html_only_count'] == 1                      # the AI source; blocked and failed pages are not in it
    assert data['failed_scrape_count'] == 4                  # 3 failed organic results + the HTML-only AI source
    assert ['ai.example', 1] in data['failed_sites']
    page = auth_client.get(f'/study/{study_id}').get_data(as_text=True)
    assert 'id="html-only-note"' in page and 'participants assess screenshots only' in page
    with app.app_context():                                  # without an assessment the HTML is enough
        db.session.get(Study, study_id).assessable_result_types_text = None
        db.session.commit()
    data = auth_client.get(f'/study/{study_id}/progress').get_json()
    assert data['html_only_count'] == 0 and data['failed_scrape_count'] == 3


def test_html_only_pages_are_not_assessed(app, study_id, failed_pages):
    from app.models import ResultAiSource, Study
    from app.utils.assignment import ITEM_TYPES, StudyRules
    ai = next(t for t in ITEM_TYPES if t.key == 'ai_source')
    with app.app_context():
        study = db.session.get(Study, study_id)
        assert failed_pages['ai_source'] not in {r[0] for r in db.session.execute(StudyRules(study).assessable(ai))}
        study.assess_failed = True                           # then opened live, like a page that failed
        assert failed_pages['ai_source'] in {r[0] for r in db.session.execute(StudyRules(study).assessable(ai))}
        db.session.rollback()


def test_html_only_pages_of_types_nobody_assesses_are_not_offered(app, make_study):
    # since 2026-12-10 the backend saves pages only classifiers use without a screenshot, on purpose: they are
    # no failed captures and must not be offered for recapture; HTML of a plain HTTP request still is
    from app.models import Result, ResultSource, Source, Study
    from app.utils.recapture import html_only_count, recapture_items
    sid = make_study(queries=1, results=1, types='')
    with app.app_context():
        r = Result.query.filter_by(study_id=sid).first()
        src = Source(url=r.url, progress=1, file_path='h.zip', capture_method='browser', capture_status='partial')
        db.session.add(src)
        db.session.flush()
        ResultSource.query.filter_by(result_id=r.id).first().source_id = src.id
        db.session.commit()
        assert recapture_items(sid) == [] and html_only_count(sid) == 0
        src.capture_method = 'http'          # HTML of a plain request (the browser failed): often incomplete
        db.session.commit()
        assert [i['reason'] for i in recapture_items(sid)] == ['partial']
        src.capture_method = 'browser'
        db.session.commit()
        db.session.get(Study, sid).assessable_result_types_text = 'organic'     # now people assess them
        db.session.commit()
        assert [i['reason'] for i in recapture_items(sid)] == ['partial']
        ResultSource.query.filter_by(result_id=r.id).first().source_id = None
        db.session.delete(src)
        db.session.commit()
