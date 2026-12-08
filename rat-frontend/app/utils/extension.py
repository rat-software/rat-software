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


def collection_of_upload(zip_ref):
    """The "collection" part of export_manifest.json (how the extension collected these results), or None."""
    if 'export_manifest.json' not in set(zip_ref.namelist()):
        return None
    try:
        data = json.loads(zip_ref.read('export_manifest.json')).get('collection')
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    return dict(data, delays_seconds=_pauses_in_seconds(data.get('delays_seconds')))


def _pauses_in_seconds(delays):
    """Extension versions up to 2.6.0 wrote the pauses in milliseconds under "delays_seconds" (5000 for 5 s).
    A pause of 1000 s or more between result pages is no real setting, so such values are milliseconds."""
    if not isinstance(delays, dict):
        return delays
    values = [v for v in (delays.get('min'), delays.get('max')) if isinstance(v, (int, float))]
    if values and max(values) >= 1000:
        return {k: (v / 1000 if isinstance(v, (int, float)) else v) for k, v in delays.items()}
    return delays


def remember_collection(study, collection):
    """Adds the settings of an upload to study.collection_settings (each different setting once)."""
    if not collection:
        return
    try:
        known = json.loads(study.collection_settings or '[]')
    except ValueError:
        known = []
    key = {k: v for k, v in collection.items() if k not in ('captchas', 'proxy_switches')}
    for entry in known:
        if {k: v for k, v in entry.items() if k not in ('captchas', 'proxy_switches', 'uploads')} == key:
            entry['captchas'] = entry.get('captchas', 0) + (collection.get('captchas') or 0)
            entry['proxy_switches'] = entry.get('proxy_switches', 0) + (collection.get('proxy_switches') or 0)
            entry['uploads'] = entry.get('uploads', 1) + 1
            break
    else:
        known.append(dict(collection, uploads=1))
    study.collection_settings = json.dumps(known)


def _num(value):
    """5.0 -> "5", 2.5 -> "2.5"."""
    return f"{value:g}" if isinstance(value, (int, float)) else str(value)


def _describe_run(run):
    """A repeat run of the extension (extension 2.10.0, collection "run"): number, planned and actual start (UTC)."""
    from datetime import datetime

    def parse(value):
        try:
            return datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        except (TypeError, ValueError):
            return None
    planned, started = parse(run.get('planned_start')), parse(run.get('started_at'))
    text = f"repeat run {run.get('number')}"
    if started:
        text += f", started {started:%Y-%m-%d %H:%M} UTC"
        if planned:
            late = int((started - planned).total_seconds() // 60)
            text += f" (planned {planned:%H:%M} UTC" + (f", {late} min late" if late >= 1 else '') + ')'
        text += ' by the researcher' if run.get('started_by') == 'user' else ' by the schedule'
    return text


def describe_collection(entry):
    """One sentence for the methods record."""
    parts = []
    if isinstance(entry.get('run'), dict):
        parts.append(_describe_run(entry['run']))
    d = _pauses_in_seconds(entry.get('delays_seconds')) or {}      # also settings saved before the fix
    if d.get('min') is not None:
        parts.append(f"pauses of {_num(d.get('min'))}-{_num(d.get('max'))} s between result pages")
    parts.append('real browser clicks on the result page (to expand AI answers and sources)' if entry.get('real_clicks')
                 else 'scripted clicks on the result page')
    if entry.get('typed_search'):
        parts.append('queries typed into the search box')
    if entry.get('mouse_movement') or entry.get('imitate_person'):
        parts.append('mouse movement imitating a person')
    if entry.get('irregular_pacing'):
        parts.append('irregular (log-normal) pacing')
    if entry.get('typing_errors'):
        parts.append('occasional typing errors while typing the query')
    if entry.get('shuffled_order'):
        parts.append('tasks in random order')
    if entry.get('proxies'):
        p = f"proxies ({entry.get('proxy_mode') or 'list'})"
        if entry.get('switch_proxy_after_captcha'):
            p += ', switched to another proxy after a captcha'
        if entry.get('switch_proxy_after_requests'):
            p += f", switched after every {entry['switch_proxy_after_requests']} requests"
        parts.append(p)
    parts.append(f"{entry.get('captchas', 0)} captcha(s)" + (f", {entry.get('proxy_switches')} proxy switch(es)"
                                                          if entry.get('proxy_switches') else ''))
    return '; '.join(parts)


def outdated_hint(version):
    """A hint for the researcher when results come from an older extension than the one RAT offers."""
    offered = extension_version()
    if not version or not offered or not _as_tuple(version) or not _as_tuple(offered):
        return None
    if _as_tuple(version) < _as_tuple(offered):
        return (f'These results were collected with extension version {version}; RAT offers version {offered}. '
                'Please update the extension (study page: Browser Extension, Download; see the guide for keeping your data).')
    return None
