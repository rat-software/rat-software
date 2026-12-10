"""
Make saved pages (ZIP files with source.html and a screenshot) smaller.

compact_zip() rewrites one ZIP:
- the screenshot is stored again as JPEG quality 85 with 4:2:0 (the setting of the backend since 2026-12-10;
  before it saved quality 100 / 4:4:4, about four times the size, without a visible difference);
  a PNG screenshot becomes screenshot.jpg
- with strip_screenshot=True the screenshot is removed (pages only classifiers use, see
  rat-frontend/app/utils/page_retention.py); the HTML and every other file stay as they are
A compacted ZIP carries the comment "rat-compact-q85" and is not touched again. The new file replaces the old
one only when it is complete (os.replace), so an interrupted run never leaves a broken page.

Used by the storage service (POST /compact) and by compact_storage.py (a whole storage folder).
"""
import io
import os
import zipfile

from PIL import Image

QUALITY = 85
MARK = b"rat-compact-q85"
SCREENSHOTS = ("screenshot.jpg", "screenshot.png")


def _jpeg(data, quality=QUALITY):
    with Image.open(io.BytesIO(data)) as img:
        if img.mode != "RGB":
            img = img.convert("RGB")
        out = io.BytesIO()
        img.save(out, format="JPEG", optimize=True, quality=quality, subsampling=2)
        return out.getvalue()


def compact_zip(path, strip_screenshot=False, quality=QUALITY):
    """Rewrite one saved page. Returns (bytes before, bytes after, what was done: 'compacted', 'stripped',
    'unchanged')."""
    before = os.path.getsize(path)
    with zipfile.ZipFile(path) as zf:
        names = zf.namelist()
        shots = [n for n in names if n in SCREENSHOTS]
        if not shots or (zf.comment == MARK and not strip_screenshot):
            return before, before, "unchanged"
        entries = []
        for info in zf.infolist():
            data = zf.read(info.filename)
            if info.filename in SCREENSHOTS:
                if strip_screenshot:
                    continue
                if zf.comment != MARK:
                    try:
                        smaller = _jpeg(data, quality)
                    except Exception:
                        smaller = None              # not a readable picture: keep it as it is
                    if smaller is not None and (info.filename == "screenshot.png" or len(smaller) < len(data) * 0.9):
                        entries.append(("screenshot.jpg", smaller))
                        continue
            entries.append((info.filename, data))
    tmp = path + ".compact-tmp"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as out:
        for name, data in entries:
            # pictures are compressed already: stored, not deflated again
            out.writestr(name, data, compress_type=zipfile.ZIP_STORED if name.endswith((".jpg", ".png", ".pdf"))
                         else zipfile.ZIP_DEFLATED)
        out.comment = MARK
    stat = os.stat(path)
    os.replace(tmp, path)
    os.utime(path, (stat.st_atime, stat.st_mtime))       # keep the date of the capture
    return before, os.path.getsize(path), "stripped" if strip_screenshot else "compacted"
