"""
Log page for super admins: central logs of frontend and backend, filtered (app/utils/log_viewer.py).
Two stores: the database (table log_entry, all servers; default when it has lines) and the log
files of this server. Read only; download of a whole day.
"""
from functools import wraps

from flask import Response, abort, render_template, request, send_file, stream_with_context, url_for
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
    db_ok = lv.db_available()
    store = request.args.get('store')
    if store not in ('db', 'files'):
        store = 'db' if db_ok else 'files'
    if store == 'db' and not db_ok:
        store = 'files'
    if store == 'db':
        dates, prefixes = lv.db_dates(), lv.db_sources()
    else:
        dates, prefixes = lv.available_dates(), sorted({f['prefix'] for f in lv.log_files()})
    date = request.args.get('date') or (dates[0] if dates else lv.today())
    if date not in dates and dates:
        date = dates[0]
    sources = [s for s in request.args.getlist('source') if s in prefixes]
    filters = lv.Filters(level=request.args.get('level', ''),
                         components=request.args.getlist('component'),
                         server=request.args.get('server', ''),
                         text=request.args.get('q', ''),
                         time_from=request.args.get('from', ''),
                         time_to=request.args.get('to', ''),
                         limit=request.args.get('limit', lv.DEFAULT_LIMIT))
    if not dates:
        day = None
    elif store == 'db':
        day = lv.read_db_day(date, sources, filters)
    else:
        day = lv.read_day(date, sources, filters)

    def with_level(level):
        args = request.args.to_dict(flat=False)
        args['level'] = [level]
        return url_for('admin_logs', **args)

    return render_template('admin/logs.html', store=store, db_ok=db_ok, dates=dates, date=date, prefixes=prefixes, sources=sources,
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


@app.route('/admin/logs/db/<date>.log')
@login_required
@super_admin_required
def admin_log_db_day(date):
    """One day of the central log in the database as a text file (format of the log files)."""
    if date not in lv.db_dates():
        abort(404)
    sources = request.args.getlist('source')
    return Response(stream_with_context(lv.db_day_text(date, sources)), mimetype='text/plain',
                    headers={'Content-Disposition': f'attachment; filename=rat-all-servers_{date}.log'})


@app.route('/admin/status')
@login_required
@super_admin_required
def admin_status():
    """System status: servers (central log), waiting work, disk space, e-mail (app/utils/system_status.py)."""
    from ..utils import system_status as st
    from ..utils.save_capacity import status_summary, WINDOW_HOURS, TYPICAL_RATE
    return render_template('admin/status.html', servers=st.servers(), queues=st.queues(), disks=st.disks(),
                           mail=st.mail_state(), quiet_minutes=st.QUIET_MINUTES, saving=status_summary(),
                           window_hours=WINDOW_HOURS, typical_rate=TYPICAL_RATE)


def design_tokens():
    """[(group, [(name, value, use), ...]), ...] from the token block at the top of static/custom.css."""
    import os
    import re
    path = os.path.join(app.static_folder, 'custom.css')
    with open(path, encoding='utf-8') as f:
        css = f.read()
    root = re.search(r':root\s*\{(.*?)\n\}', css, re.S)
    groups, current = [], None
    for line in (root.group(1) if root else '').splitlines():
        line = line.strip()
        group = re.fullmatch(r'/\*\s*(.+?)\s*\*/', line)
        if group:
            current = (group.group(1), [])
            groups.append(current)
            continue
        token = re.match(r'(--rat-[a-z0-9-]+):\s*([^;]+);\s*(?:/\*\s*(.*?)\s*\*/)?', line)
        if token and current is not None:
            current[1].append((token.group(1), token.group(2).strip(), token.group(3) or ''))
    return groups


@app.route('/admin/styleguide')
@login_required
@super_admin_required
def admin_styleguide():
    """The building blocks of the researcher pages (custom.css): colours, type, buttons, cards, hints, forms, links."""
    return render_template('admin/styleguide.html', token_groups=design_tokens())
