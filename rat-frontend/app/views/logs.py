"""
Log page for super admins: central logs of frontend and backend, filtered (app/utils/log_viewer.py).
Read only; download of a whole day file.
"""
from functools import wraps

from flask import abort, render_template, request, send_file, url_for
from flask_login import current_user
from flask_security import login_required

from .. import app
from ..utils import log_viewer as lv

SUPER_ADMIN_ROLE_NAME = 'Super Admin'


def super_admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        is_super = getattr(current_user, 'super_admin', False) is True or \
            any(getattr(r, 'name', None) == SUPER_ADMIN_ROLE_NAME for r in getattr(current_user, 'roles', []) or [])
        if not is_super:
            abort(403)
        return view(*args, **kwargs)
    return wrapped


@app.route('/admin/logs')
@login_required
@super_admin_required
def admin_logs():
    dates = lv.available_dates()
    date = request.args.get('date') or (dates[0] if dates else lv.today())
    if date not in dates and dates:
        date = dates[0]
    prefixes = sorted({f['prefix'] for f in lv.log_files()})
    sources = [s for s in request.args.getlist('source') if s in prefixes]
    filters = lv.Filters(level=request.args.get('level', ''),
                         components=request.args.getlist('component'),
                         server=request.args.get('server', ''),
                         text=request.args.get('q', ''),
                         time_from=request.args.get('from', ''),
                         time_to=request.args.get('to', ''),
                         limit=request.args.get('limit', lv.DEFAULT_LIMIT))
    day = lv.read_day(date, sources, filters) if dates else None

    def with_level(level):
        args = request.args.to_dict(flat=False)
        args['level'] = [level]
        return url_for('admin_logs', **args)

    return render_template('admin/logs.html', dates=dates, date=date, prefixes=prefixes, sources=sources,
                           filters=filters, day=day, levels=lv.LEVELS, log_dirs=lv.log_dirs(),
                           limits=[200, 500, 1000, 5000], today=lv.today(), with_level=with_level)


@app.route('/admin/logs/file/<name>')
@login_required
@super_admin_required
def admin_log_file(name):
    f = lv.find_file(name)
    if f is None:
        abort(404)
    return send_file(f['path'], mimetype='text/plain', as_attachment=True, download_name=f['name'])
