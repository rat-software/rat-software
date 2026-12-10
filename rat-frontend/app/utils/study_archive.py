"""
Archive of a study's captured pages for the report export (optional part of the export ZIP):
screenshots and source code of every SERP page and of every scraped result page.

The files live in the storage service as one ZIP per page (screenshot + source.html, or
source.pdf). They are read from the local STORAGE_FOLDER when the storage service runs on the
same server, otherwise downloaded via its /download endpoint (API key), and unpacked into:

    archive/serps/<search engine>/<query>_p<page>_<serp id>/screenshot.jpg, source.html
    archive/sources/<source id>_<domain>/source.html, screenshot.jpg | source.pdf
    archive/images/<image result id>/...           (image results with their own file)
    archive/index.csv                              which folder belongs to which result
"""
import csv
import io
import os
import re
import threading
import zipfile
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

import requests
from sqlalchemy import text

from .. import app, db
from .net import server_side_url

FETCH_THREADS = 8
INDEX_COLUMNS = ['Type', 'ID', 'Query', 'Search Engine', 'Page', 'Position', 'URL', 'Folder', 'Status']
STORED_TYPES = ('.jpg', '.jpeg', '.png', '.gif', '.pdf', '.webp')   # already compressed


def _slug(value, length=40):
    value = re.sub(r'[^A-Za-z0-9._-]+', '_', str(value or '')).strip('_.')
    return value[:length] or 'x'


def _domain(url):
    try:
        return (urlsplit(url).hostname or '').removeprefix('www.')
    except Exception:
        return ''


def storage_download_url(filename):
    """URL of /download/<filename>, following the same rule as the upload (see views/study.py)."""
    base = server_side_url(app.config.get('STORAGE_BASE_URL') or '').rstrip('/')
    if not base:
        return None
    if '127.0.0.1' in base or 'localhost' in base or '/storage' in base:
        return f"{base}/download/{filename}"
    return f"{base}/storage/download/{filename}"


class StorageReader:
    """Read stored files: local storage folder first, else the storage service."""

    def __init__(self):
        self.folder = app.config.get('STORAGE_FOLDER') or ''
        self.api_key = app.config.get('API_UPLOAD_KEY') or ''
        self._local = threading.local()

    def _session(self):
        if not hasattr(self._local, 'session'):
            self._local.session = requests.Session()
        return self._local.session

    def read(self, filename):
        """File content, or None if it cannot be found."""
        name = os.path.basename(filename or '')
        if not name:
            return None
        if self.folder and os.path.isdir(self.folder):
            path = os.path.join(self.folder, name)
            if os.path.isfile(path):
                with open(path, 'rb') as f:
                    return f.read()
        url = storage_download_url(name)
        if not url:
            return None
        for attempt in range(2):
            try:
                r = self._session().get(url, headers={'X-API-Key': self.api_key}, timeout=60)
                if r.status_code == 404:
                    return None
                r.raise_for_status()
                return r.content
            except requests.RequestException:
                if attempt == 1:
                    app.logger.warning("Archive: could not download %s from the storage service", name)
        return None


def archive_entries(study_id):
    """
    Index rows of the archive and the stored file of each folder.
    Returns (rows, files) with files = {folder: stored file name}.
    """
    p = {'sid': study_id}
    q = lambda sql: db.session.execute(text(sql), p).all()   # noqa: E731
    rows, files = [], {}

    for s_id, page, engine, file_path, query in q("""
            SELECT s.id, s.page, s.engine_text, s.file_path, qry.query
            FROM serp s LEFT JOIN query qry ON s.query = qry.id
            WHERE s.study = :sid ORDER BY qry.query, s.engine_text, s.page, s.id"""):
        folder = f"serps/{_slug(engine, 30)}/{_slug(query)}_p{page or 1}_{s_id}" if file_path else ''
        if file_path:
            files[folder] = file_path
        rows.append(['SERP', s_id, query, engine, page, '', '', folder, 'ok' if file_path else 'no files'])

    def source_folder(src_id, file_path, src_url):
        # one folder per stored source (named after the source's own URL): results that share
        # a source point to the same folder
        if not file_path or file_path == _EXPIRED:
            return ''
        folder = f"sources/{src_id}_{_slug(_domain(src_url), 40)}"
        files[folder] = file_path
        return folder

    for r_id, pos, engine, url, query, src_id, file_path, src_url in q("""
            SELECT r.id, r.position, r.engine_text, r.url, qry.query, src.id, CASE WHEN src.capture_status = 'expired' THEN '-expired-' ELSE src.file_path END, src.url
            FROM result r
            LEFT JOIN query qry ON r.query = qry.id
            LEFT JOIN result_source rs ON rs.result = r.id
            LEFT JOIN source src ON src.id = rs.source
            WHERE r.study = :sid ORDER BY qry.query, r.engine_text, r.position, r.id"""):
        folder = source_folder(src_id, file_path, src_url)
        rows.append(['Search Result', r_id, query, engine, '', pos, url, folder, _status(folder, file_path)])

    for a_id, pos, engine, url, query, src_id, file_path, src_url in q("""
            SELECT ras.id, ras.position, ras.engine_text, ras.url, qry.query, src.id, CASE WHEN src.capture_status = 'expired' THEN '-expired-' ELSE src.file_path END, src.url
            FROM result_ai_source ras
            LEFT JOIN query qry ON ras.query = qry.id
            LEFT JOIN source src ON src.id = ras.source
            WHERE ras.study = :sid ORDER BY qry.query, ras.engine_text, ras.result_ai, ras.position, ras.id"""):
        folder = source_folder(src_id, file_path, src_url)
        rows.append(['AI Source', a_id, query, engine, '', pos, url, folder, _status(folder, file_path)])

    for i_id, pos, engine, url, query, own_file, src_id, src_file, src_url in q("""
            SELECT ri.id, ri.position, ri.engine_text, ri.source_url, qry.query, ri.file_path, src.id, CASE WHEN src.capture_status = 'expired' THEN '-expired-' ELSE src.file_path END, src.url
            FROM result_image ri
            LEFT JOIN query qry ON ri.query = qry.id
            LEFT JOIN source src ON src.id = ri.source
            WHERE ri.study = :sid ORDER BY qry.query, ri.engine_text, ri.position, ri.id"""):
        if own_file:
            folder = f"images/{i_id}"
            files[folder] = own_file
        else:
            folder = source_folder(src_id, src_file, src_url)
        rows.append(['Image Result', i_id, query, engine, '', pos, url, folder, _status(folder, own_file or src_file)])

    return rows, files


_EXPIRED = '-expired-'   # a page removed after the retention period (app/utils/page_retention.py)


def _status(folder, file_path):
    if folder:
        return 'ok'
    return 'removed after the retention period' if file_path == _EXPIRED else 'not scraped'


def count_archive_files(study_id):
    """Number of stored page files of a study (for the export page)."""
    p = {'sid': study_id}
    return db.session.execute(text("""
        SELECT (SELECT count(*) FROM serp WHERE study = :sid AND file_path IS NOT NULL)
             + (SELECT count(DISTINCT src.id) FROM source src WHERE src.file_path IS NOT NULL
                    AND COALESCE(src.capture_status, '') <> 'expired' AND src.id IN (
                    SELECT rs.source FROM result_source rs JOIN result r ON r.id = rs.result WHERE r.study = :sid
                    UNION SELECT source FROM result_ai_source WHERE study = :sid
                    UNION SELECT source FROM result_image WHERE study = :sid))
             + (SELECT count(*) FROM result_image WHERE study = :sid AND file_path IS NOT NULL)
    """), p).scalar() or 0


def _write_file(z, folder, name, data):
    arcname = f"archive/{folder}/{name}"
    compress = zipfile.ZIP_STORED if name.lower().endswith(STORED_TYPES) else zipfile.ZIP_DEFLATED
    z.writestr(arcname, data, compress_type=compress)


def write_archive(z, study_id, progress=None, reader=None):
    """
    Add the archive to the open ZipFile ``z``. Returns (files written, files missing).
    Each stored ZIP is unpacked into its folder; other files (e.g. a PDF) are copied as they are.
    """
    rows, files = archive_entries(study_id)
    reader = reader or StorageReader()
    folders = list(files)
    missing = set()
    done = 0
    with ThreadPoolExecutor(max_workers=FETCH_THREADS) as pool:
        for start in range(0, len(folders), 64):
            chunk = folders[start:start + 64]
            for folder, data in zip(chunk, pool.map(lambda f: reader.read(files[f]), chunk)):
                if data is None:
                    missing.add(folder)
                    continue
                stored = os.path.basename(files[folder])
                if zipfile.is_zipfile(io.BytesIO(data)):
                    with zipfile.ZipFile(io.BytesIO(data)) as inner:
                        for member in inner.namelist():
                            name = os.path.basename(member)
                            if name:
                                _write_file(z, folder, name, inner.read(member))
                else:
                    _write_file(z, folder, stored, data)
                done += 1
            if progress:
                progress(f"Archive: {min(start + 64, len(folders))}/{len(folders)} files")

    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(INDEX_COLUMNS)
    for row in rows:
        if row[7] in missing:
            row = row[:7] + [row[7], 'file missing in storage']
        writer.writerow(['' if v is None else v for v in row])
    z.writestr('archive/index.csv', '﻿' + out.getvalue())
    return done, len(missing)
