"""
Recapture of failed pages with the RAT browser extension (see app/utils/recapture.py):
task file download and import of the extension's result ZIP.
"""
import json

from flask import Response, flash, redirect, render_template, request, url_for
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
    from .study import upload_to_storage
    study = db.get_or_404(Study, int(id))
    files = [f for f in request.files.getlist('recapture_file') if f and f.filename]
    if not files:
        flash('Please choose the ZIP file(s) the extension created.', 'warning')
        return redirect(url_for('recapture', id=study.id))
    stats = {'imported': 0, 'partial': 0, 'skipped': 0, 'reclassified': 0, 'reasons': {}}
    failed = []
    for file in sorted(files, key=lambda f: f.filename):
        try:
            one = import_recapture(study, file.stream, upload_to_storage)
        except RecaptureError as e:
            db.session.rollback()
            failed.append(f'{file.filename}: {e}')
            continue
        for k in ('imported', 'partial', 'skipped', 'reclassified'):
            stats[k] += one[k]
        for reason, n in one['reasons'].items():
            stats['reasons'][reason] = stats['reasons'].get(reason, 0) + n
    if failed and not stats['imported'] and len(failed) == len(files):
        flash(escape(' '.join(failed)), 'danger')
        return redirect(url_for('recapture', id=study.id))
    message = (f"{len(files) - len(failed)} file(s): " if len(files) > 1 else '') + f"{stats['imported']} page(s) imported"
    if stats['partial']:
        message += f" ({stats['partial']} without screenshot)"
    if stats['reclassified']:
        message += f"; {stats['reclassified']} earlier classifier result(s) of these pages are recomputed"
    if stats['skipped']:
        details = '; '.join(f'{n}× {reason}' for reason, n in stats['reasons'].items())
        message += f", {stats['skipped']} skipped: {details}"
    if failed:
        message += '. Not imported: ' + ' '.join(failed)
    flash(escape(message) + '.', 'success' if stats['imported'] and not failed else 'warning')
    return redirect(url_for('recapture', id=study.id))
