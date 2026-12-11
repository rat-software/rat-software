"""
Which optional backend services this RAT offers.

The query sampler needs Google Ads access, which is set up on a backend server (docker/query_sampler.env,
docker/README.md "Query sampler"). Every backend reports whether it has that access (table service_status,
rat-backend/query_sampler/db.py report_service_status) every 10 minutes. The frontend offers query sampler
studies only while a backend reported it ready in the last hour: another institution's RAT without Google Ads
access does not offer a function whose studies would wait forever.

QUERY_SAMPLER in the settings overrides it: "on" (always offer it), "off" (never), "auto" (the default).
"""
from datetime import datetime, timedelta

from flask import current_app, g, has_request_context

from .. import app, db

FRESH = timedelta(hours=1)


def query_sampler_state():
    """(available, detail) of the query sampler; detail says why not (for super admins)."""
    mode = str(current_app.config.get('QUERY_SAMPLER') or 'auto').strip().lower()
    if mode == 'on':
        return True, 'switched on (QUERY_SAMPLER=on)'
    if mode == 'off':
        return False, 'switched off (QUERY_SAMPLER=off)'
    from ..models import ServiceStatus
    try:
        rows = ServiceStatus.query.filter_by(service='query_sampler').all()
    except Exception:                           # table not there yet (database not migrated)
        db.session.rollback()
        return False, 'no backend has reported yet'
    fresh = [r for r in rows if r.updated_at and r.updated_at >= datetime.utcnow() - FRESH]
    if any(r.ok for r in fresh):
        return True, 'ready on ' + ', '.join(sorted(r.server for r in fresh if r.ok))
    if fresh:
        return False, '; '.join(f'{r.server}: {r.detail}' for r in sorted(fresh, key=lambda r: r.server))
    if rows:
        return False, 'no backend has reported in the last hour (is the backend running?)'
    return False, 'no backend has reported yet'


def query_sampler_available():
    """Asked by the menu on every page: once per request."""
    if not has_request_context():
        return query_sampler_state()[0]
    if '_rat_qs_available' not in g:
        g._rat_qs_available = query_sampler_state()[0]
    return g._rat_qs_available


@app.context_processor
def inject_query_sampler():
    """query_sampler_available() in templates (asked only where a template uses it)."""
    return {'query_sampler_available': query_sampler_available}
