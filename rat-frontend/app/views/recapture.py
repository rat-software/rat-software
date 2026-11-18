"""
Recapture of failed pages with the RAT browser extension (see app/utils/recapture.py):
task file download and import of the extension's result ZIP.
"""
import json

from flask import Response, flash, jsonify, redirect, render_template, request, url_for
from flask_security import login_required
from markupsafe import escape

from .. import app, db
from ..models import Study
from ..utils.access import study_access_required
from ..utils.recapture import PART_SIZE, RecaptureError, import_recapture, recapture_items, task_file


@app.route('/study/<id>/recapture')
@login_required
@study_access_required()
def recapture(id):
    study = db.get_or_404(Study, int(id))
    items = recapture_items(study.id)
    reasons = {}
    for item in items:
        reasons[item['reason']] = reasons.get(item['reason'], 0) + 1
    parts = -(-len(items) // PART_SIZE)
    return render_template('studies/recapture.html', study=study, total=len(items), reasons=reasons,
                           parts=parts, part_size=PART_SIZE)


@app.route('/study/<id>/recapture/tasks/<int:part>')
@login_required
@study_access_required()
def recapture_tasks(id, part):
    study = db.get_or_404(Study, int(id))
    data = task_file(study, part)
    if data is None:
        flash('There is nothing to recapture in this part.', 'info')
        return redirect(url_for('recapture', id=study.id))
    name = f"rat_recapture_study{study.id}_part{part}of{data['parts']}.json"
    return Response(json.dumps(data, ensure_ascii=False, indent=1), mimetype='application/json',
                    headers={'Content-Disposition': f'attachment; filename={name}'})


@app.route('/study/<id>/recapture/import', methods=['POST'])
@login_required
@study_access_required()
def recapture_import(id):
    """
    Imports the result files of the extension. Without JavaScript all files come in one request.
    With JavaScript the page sends one file per request (nginx: 1 GB and 300 s per request) and gets
    the numbers back as JSON; a last request (summary=...) adds them up and shows the message.
    """
    from .study import upload_to_storage
    study = db.get_or_404(Study, int(id))
    fetch = request.headers.get('X-Requested-With') == 'fetch'
    if fetch and request.form.get('summary'):
        try:
            parts = json.loads(request.form['summary'])[:500]
            stats, failed = _empty_stats(), []
            for part in parts:
                if part.get('ok'):
                    _add_stats(stats, part.get('stats') or {})
                else:
                    failed.append(f"{str(part.get('name', ''))[:200]}: {str(part.get('error', 'error'))[:300]}")
        except (ValueError, TypeError, AttributeError):
            return jsonify({'ok': False, 'redirect': url_for('recapture', id=study.id)})
        _flash_summary(stats, failed, len(parts))
        return jsonify({'ok': True, 'redirect': url_for('recapture', id=study.id)})

    files = [f for f in request.files.getlist('recapture_file') if f and f.filename]
    if not files:
        if fetch:
            return jsonify({'ok': False, 'error': 'no file'}), 400
        flash('Please choose the ZIP file(s) the extension created.', 'warning')
        return redirect(url_for('recapture', id=study.id))
    stats = _empty_stats()
    failed = []
    for file in sorted(files, key=lambda f: f.filename):
        try:
            one = import_recapture(study, file.stream, upload_to_storage)
        except RecaptureError as e:
            db.session.rollback()
            failed.append(f'{file.filename}: {e}')
            continue
        _add_stats(stats, one)
    if fetch:
        if failed:
            return jsonify({'ok': False, 'error': failed[0].split(': ', 1)[-1]})
        return jsonify({'ok': True, 'stats': stats})
    _flash_summary(stats, failed, len(files))
    return redirect(url_for('recapture', id=study.id))


def _empty_stats():
    return {'imported': 0, 'partial': 0, 'skipped': 0, 'reclassified': 0, 'reasons': {}}


def _add_stats(stats, one):
    for k in ('imported', 'partial', 'skipped', 'reclassified'):
        stats[k] += int(one.get(k) or 0)
    if one.get('extension_version'):
        stats['extension_version'] = one['extension_version']
    for reason, n in (one.get('reasons') or {}).items():
        stats['reasons'][str(reason)[:200]] = stats['reasons'].get(str(reason)[:200], 0) + int(n)


def _flash_summary(stats, failed, n_files):
    if failed and not stats['imported'] and len(failed) == n_files:
        flash(escape(' '.join(failed)), 'danger')
        return
    message = (f"{n_files - len(failed)} file(s): " if n_files > 1 else '') + f"{stats['imported']} page(s) imported"
    if stats['partial']:
        message += f" ({stats['partial']} without screenshot)"
    if stats['reclassified']:
        message += f"; {stats['reclassified']} earlier classifier result(s) of these pages are recomputed"
    if stats['skipped']:
        details = '; '.join(f'{n}× {reason}' for reason, n in stats['reasons'].items())
        message += f", {stats['skipped']} skipped: {details}"
    if failed:
        message += '. Not imported: ' + ' '.join(failed)
    from ..utils.extension import outdated_hint
    hint = outdated_hint(stats.get('extension_version'))
    flash(escape(message) + '.' + (' ' + escape(hint) if hint else ''), 'success' if stats['imported'] and not failed else 'warning')
