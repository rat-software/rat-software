"""
Recapture of pages the scraper could not capture (anti-bot pages, errors, HTML-only captures).

1. RAT exports a task file (JSON) with the pages of a study that have no complete capture.
   It contains only result ids and URLs: no credentials, no other study data.
2. The RAT browser extension opens the pages in the researcher's own browser. When a page shows
   a check ("verify you are human"), the extension waits for the person; it never solves
   anything itself. It saves screenshot + HTML into a result ZIP with a manifest.
3. The ZIP is uploaded here: every capture is checked against the study (only pages of this
   study, only pages without a complete capture), stored in the storage service and marked
   as captured by the extension (source.capture_method = 'extension').
"""
import io
import json
import re
import zipfile
from datetime import datetime

from sqlalchemy import text

from .. import db
from ..models import ClassifierIndicator, ClassifierResult, Result, ResultAiSource, ResultSource, Source

TASK_FORMAT = 'rat-recapture-tasks'
RESULT_FORMAT = 'rat-recapture-result'
PART_SIZE = 100
MAX_FILE_BYTES = 40 * 1024 * 1024        # one screenshot or HTML file
MAX_ITEMS = 1000
FOLDER_RE = re.compile(r'^[A-Za-z0-9_-]{1,80}$')
KEY_RE = re.compile(r'^(result|ai_source):(\d+)$')


def recapture_items(study_id):
    """Pages of the study without a complete capture: given up after 3 attempts, blocked or HTML only. A page saved
    as HTML only by the browser counts only for result types people assess: for the others the backend saves no
    screenshot on purpose, and the HTML is the real page (classifiers use it). Other HTML-only pages (a plain
    HTTP request after the browser failed, often incomplete; an extension capture without screenshot) are offered
    for every result type."""
    from ..models import Study
    from .collection import needed_page_types
    assessed = needed_page_types(db.session.get(Study, study_id), for_assessment_only=True)
    p = {'sid': study_id}
    items, seen = [], set()
    for rid, url, status, method in db.session.execute(text("""
            SELECT r.id, r.url, src.capture_status, src.capture_method
            FROM result r
            JOIN result_source rs ON rs.result = r.id
            LEFT JOIN source src ON src.id = rs.source
            WHERE r.study = :sid
              AND ((rs.progress = -1 AND rs.counter >= 3) OR src.capture_status IN ('blocked', 'partial'))
            ORDER BY r.id"""), p):
        key = f'result:{rid}'
        if status == 'partial' and method == 'browser' and 'organic' not in assessed:
            continue
        if key not in seen and _is_web_url(url):
            seen.add(key)
            items.append({'key': key, 'url': url, 'reason': status or 'failed'})
    for aid, url, status, method in db.session.execute(text("""
            SELECT ras.id, ras.url, src.capture_status, src.capture_method
            FROM result_ai_source ras
            LEFT JOIN source src ON src.id = ras.source
            WHERE ras.study = :sid
              AND ((ras.progress = -1 AND ras.counter >= 3) OR src.capture_status IN ('blocked', 'partial'))
            ORDER BY ras.id"""), p):
        key = f'ai_source:{aid}'
        if status == 'partial' and method == 'browser' and 'ai_source' not in assessed:
            continue
        if key not in seen and _is_web_url(url):
            seen.add(key)
            items.append({'key': key, 'url': url, 'reason': status or 'failed'})
    return items


def html_only_count(study_id, only=None):
    """Pages of the study saved without a screenshot (only the HTML). Classifiers use their HTML, but participants
    assess screenshots only: for the assessment they count as not saved. only: page types ('organic', 'ai_source')."""
    kinds = {'result': 'organic', 'ai_source': 'ai_source'}
    return sum(1 for i in recapture_items(study_id)
               if i['reason'] == 'partial' and (only is None or kinds[i['key'].split(':')[0]] in only))


def _is_web_url(url):
    return isinstance(url, str) and url.strip().lower().startswith(('http://', 'https://'))


def task_file(study, part):
    """Task file (dict) of one part (1-based, PART_SIZE pages each), or None if there is no such part."""
    items = recapture_items(study.id)
    parts = max(1, -(-len(items) // PART_SIZE))
    if part < 1 or part > parts or not items:
        return None
    return {
        'format': TASK_FORMAT,
        'version': 1,
        'study_id': study.id,
        'study_name': study.name,
        'part': part,
        'parts': parts,
        'created_at': datetime.utcnow().strftime('%Y-%m-%dT%H:%M:%SZ'),
        'items': items[(part - 1) * PART_SIZE:part * PART_SIZE],
    }


class RecaptureError(Exception):
    """The uploaded file is not a usable recapture result."""


def import_recapture(study, file_obj, upload):
    """
    Import a result ZIP of the extension. ``upload(zip_bytes, filename)`` stores a file in the
    storage service and returns its name (views.study.upload_to_storage).
    Returns counts: imported, partial (HTML only), skipped (+ reasons).
    """
    try:
        z = zipfile.ZipFile(file_obj)
    except zipfile.BadZipFile:
        raise RecaptureError('This is not a ZIP file.')
    try:
        manifest = json.loads(z.read('manifest.json').decode('utf-8'))
    except KeyError:
        raise RecaptureError('The ZIP has no manifest.json. Please upload the file the extension created.')
    except ValueError:
        raise RecaptureError('manifest.json could not be read.')
    if manifest.get('format') != RESULT_FORMAT:
        raise RecaptureError('This is not a recapture result of the RAT extension.')
    if manifest.get('study_id') != study.id:
        raise RecaptureError(f"This file belongs to study {manifest.get('study_id')}, not to this study.")
    items = manifest.get('items') or []
    if not isinstance(items, list) or len(items) > MAX_ITEMS:
        raise RecaptureError('The manifest has no valid list of pages.')

    open_keys = {i['key'] for i in recapture_items(study.id)}
    names = set(z.namelist())
    stats = {'imported': 0, 'partial': 0, 'skipped': 0, 'reclassified': 0, 'reasons': {},
             'extension_version': manifest.get('extension_version')}

    def skip(reason):
        stats['skipped'] += 1
        stats['reasons'][reason] = stats['reasons'].get(reason, 0) + 1

    for item in items:
        if not isinstance(item, dict) or item.get('status') != 'captured':
            skip('not captured in the browser (skipped or blocked)')
            continue
        key, folder = str(item.get('key', '')), str(item.get('folder', ''))
        if not KEY_RE.match(key) or not FOLDER_RE.match(folder):
            skip('invalid entry')
            continue
        if key not in open_keys:
            skip('not an open page of this study (or already captured)')
            continue
        html = _read(z, names, f'items/{folder}/source.html')
        shot = _read(z, names, f'items/{folder}/screenshot.jpg')
        if not html:
            skip('no HTML in the file')
            continue
        stored = _storage_zip(html, shot)
        file_name = upload(stored, f'recapture_{key.replace(":", "_")}_{datetime.utcnow():%Y%m%d%H%M%S}.zip')
        if not file_name:
            raise RecaptureError('The files could not be stored (storage service not reachable). Nothing more was imported.')
        stats['reclassified'] += _attach(key, item, file_name, has_screenshot=bool(shot))
        db.session.commit()
        open_keys.discard(key)
        stats['imported'] += 1
        if not shot:
            stats['partial'] += 1
    return stats


def _read(z, names, name):
    if name not in names:
        return None
    info = z.getinfo(name)
    if info.file_size > MAX_FILE_BYTES:
        return None
    return z.read(name)


def _storage_zip(html, screenshot):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as out:
        out.writestr('source.html', html)
        if screenshot:
            out.writestr('screenshot.jpg', screenshot)
    return buf.getvalue()


def _attach(key, item, file_name, has_screenshot):
    """
    Point the result / AI source to a source holding the new capture. Classifier results of
    every result and AI source that uses this source are removed, so the classifiers compute
    them from the new capture (a 'source_failed' entry or a score from the HTML-only capture
    would stay otherwise). Returns the number of removed classifier results.
    """
    kind, item_id = KEY_RE.match(key).groups()
    now = datetime.utcnow()
    captured = str(item.get('captured_at') or now.isoformat())[:40]
    note = f"Captured manually in the browser with the RAT extension ({captured})"
    if item.get('waited_for_check'):
        note += "; a check page was completed by the researcher"

    def fill(source, url):
        if source is None:
            source = Source(url=url, created_at=now)
            db.session.add(source)
        if source.error_code and 'RAT extension' not in source.error_code:
            note_full = f"{note}; before: {source.error_code}"[:2000]
        else:
            note_full = note
        source.file_path = file_name
        source.progress = 1
        source.content_type = 'text/html'
        source.status_code = 200
        source.error_code = note_full
        source.capture_method = 'extension'
        source.capture_status = 'complete' if has_screenshot else 'partial'
        source.created_at = now
        db.session.flush()
        # results and AI sources that share this source (same URL) now have it too
        if source.id is not None:
            for link in ResultSource.query.filter(ResultSource.source_id == source.id).all():
                link.progress = 1
            for other in ResultAiSource.query.filter(ResultAiSource.source_id == source.id).all():
                other.progress = 1
        return source

    if kind == 'result':
        result = db.session.get(Result, int(item_id))
        links = ResultSource.query.filter_by(result_id=result.id).all()
        source = next((l.source for l in links if l.source is not None), None)
        source = fill(source, result.url)
        if not links:
            links = [ResultSource(result_id=result.id, counter=0)]
            db.session.add(links[0])
        for link in links:
            link.source_id = source.id
            link.progress = 1
            link.created_at = now
    else:
        ai_source = db.session.get(ResultAiSource, int(item_id))
        current = db.session.get(Source, ai_source.source_id) if ai_source.source_id else None
        source = fill(current, ai_source.url)
        ai_source.source_id = source.id
        ai_source.progress = 1
    return _drop_classifications(source.id)


def _drop_classifications(source_id):
    result_ids = [r for (r,) in db.session.query(ResultSource.result_id).filter(ResultSource.source_id == source_id)]
    ai_ids = [a for (a,) in db.session.query(ResultAiSource.id).filter(ResultAiSource.source_id == source_id)]
    removed = 0
    for model in (ClassifierResult, ClassifierIndicator):
        q = db.session.query(model).filter(db.or_(model.result_id.in_(result_ids or [-1]),
                                                   model.result_ai_source_id.in_(ai_ids or [-1])))
        n = q.delete(synchronize_session=False)
        if model is ClassifierResult:
            removed = n
    return removed
