"""Version of the browser extension offered for download (app/static/rat-extension.zip)."""
import json
import os
import zipfile

from .. import app

EXTENSION_ZIP = os.path.join(app.root_path, "static", "rat-extension.zip")
_cache = {"mtime": None, "version": None}


def extension_version():
    """
    Read the version from manifest.json inside the offered ZIP, so the version
    shown in the interface always matches the file users download.
    Re-read only when the ZIP file changes.
    """
    try:
        mtime = os.path.getmtime(EXTENSION_ZIP)
        if mtime != _cache["mtime"]:
            with zipfile.ZipFile(EXTENSION_ZIP) as z:
                name = next(n for n in z.namelist() if n.rsplit("/", 1)[-1] == "manifest.json")
                _cache["version"] = json.loads(z.read(name)).get("version")
            _cache["mtime"] = mtime
    except (OSError, StopIteration, ValueError, zipfile.BadZipFile):
        app.logger.warning("Could not read the extension version from %s", EXTENSION_ZIP)
        return None
    return _cache["version"]


@app.context_processor
def inject_extension_version():
    return {"extension_version": extension_version()}


def _as_tuple(version):
    try:
        return tuple(int(x) for x in str(version).strip().split('.'))
    except ValueError:
        return None


def version_of_upload(zip_ref):
    """Extension version that created an uploaded results ZIP: export_manifest.json, else the activity log."""
    import re
    names = set(zip_ref.namelist())
    if 'export_manifest.json' in names:
        try:
            return json.loads(zip_ref.read('export_manifest.json')).get('extension_version')
        except ValueError:
            pass
    if 'activity_log.txt' in names:
        found = re.findall(r'RAT extension v(\d+(?:\.\d+)+)', zip_ref.read('activity_log.txt').decode('utf-8', 'replace'))
        if found:
            return max(found, key=lambda v: _as_tuple(v) or ())
    return None


def outdated_hint(version):
    """A hint for the researcher when results come from an older extension than the one RAT offers."""
    offered = extension_version()
    if not version or not offered or not _as_tuple(version) or not _as_tuple(offered):
        return None
    if _as_tuple(version) < _as_tuple(offered):
        return (f'These results were collected with extension version {version}; RAT offers version {offered}. '
                'Please update the extension (study page: Browser Extension, Download; see the guide for keeping your data).')
    return None
