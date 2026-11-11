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
