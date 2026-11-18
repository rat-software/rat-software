"""
Participant module for the RAT application.

This module handles participant workflow loops, including generation metrics 
for researcher dashboards, individual task completion stats for participant 
landing panels, concurrent signup pipelines, and session recovery routes.
"""

from .. import app, db
from ..utils import assignment
from ..utils.access import study_access_required, can_access_study
from ..utils.participant_session import participant_required, remember_participant, check_code
from flask_security import login_required
from app.models import (Study, Participant, Answer, Result, Question, ResultAi, 
                        ResultChatbot, ResultSource, Serp, RangeStudy, ResultType, AnalyticsEvent, Query,
                        ResultAiSource, ResultImage, ParticipantLoginFailure)
from ..forms import JoinForm, ParticipantLogInForm, ConfirmationForm
from flask import render_template, flash, redirect, url_for, request, send_file, abort
from markupsafe import escape
from datetime import datetime
from flask_login import logout_user
import random
from io import BytesIO
import sqlalchemy
from sqlalchemy import func, update, or_, and_, literal_column, case
from ..helpers import clean_filter_string
from datetime import timedelta

@app.route('/study/<id>/participants')
@login_required
@study_access_required()
def participants(id):
    """
    Renders the study participant tracking overview panel for the researcher dashboard.

    Calculates task progression markers (answered, skipped, and open counts)
    for every connected user relative to fixed structural study limit parameters.

    Args:
        id (str): Unique primary identifier of the parent Study record.

    Returns:
        str: Rendered researcher-facing participants list view layout.
    """
    study = Study.query.get_or_404(id)
    # Same numbers as the participant sees (app/utils/assignment.py summary): one query per item type
    # for the whole study, counted against what can actually be assessed under the current settings.
    rows = assignment.progress_rows(study)
    totals = assignment.assessable_totals(study)
    info = []
    for participant in study.participants:
        n = assignment.summary(study, rows.get(participant.id, {}), totals)
        info.append([participant, n['all'], n['open'], n['closed'], n['skipped']])

    return render_template('participants/participants.html', study=study, info=info)


@app.route('/participant/<id>', methods=["GET", "POST"])
@participant_required(arg='id')
def participant(id):
    """
    Renders the task gateway cockpit or resume panel for an active participant.

    Compiles task stats across all studies linked to the user profile 
    and handles file compilation downloads for localized session identity backups.

    Args:
        id (str): Unique primary identifier matching the target Participant record.

    Returns:
        Response: Rendered participant landing page context or secure identity text stream.
    """
    logout_user()
    participant = Participant.query.get_or_404(id)
    base = request.url_root
    form = ConfirmationForm()
    
    info = []
    for study in participant.studies:
        if not study.questions:
            info.append([study.id, 0, 0, 0, 0, study.name])
            continue
        n = assignment.summary(study, assignment.participant_progress(study, participant),
                               assignment.assessable_totals(study))
        info.append([study.id, n['all'], n['open'], n['closed'], n['skipped'], study.name])

    if request.method == 'POST':
        if 'download' in request.form:
            buffer = BytesIO()
            return_url = base + "resume/" + str(participant.id) + '/' + str(participant.password)
            text = 'Username: %s\nCode: %d\nReturn URL: %s' % (participant.name, participant.password, return_url)
            buffer.write(text.encode('utf-8'))
            buffer.seek(0)
            return send_file(buffer, as_attachment=True, download_name='RAT_return.txt', mimetype='text/csv')

    return render_template('participants/participant.html',
                           participant=participant,
                           info=info,
                           base=base,
                           form=form)

@app.route('/study/<study_id>/participant/new', methods=["GET", "POST"])
@app.route('/join/<study_id>', methods=["GET", "POST"])
def new_participant(study_id):
    """
    Registers a new anonymous participant and assigns them to the chosen study context.

    Generates safe serialized account handles using auto-increment routines without 
    requiring restrictive thread locking mechanisms.

    Args:
        study_id (str): Unique primary identifier of the chosen targeted Study.

    Returns:
        Response: A redirect instruction to the personal cockpit screen, or the access view.
    """
    logout_user()
    form = JoinForm()
    if not form.is_submitted() or not form.new.data:
        if form.is_submitted() and form.returning.data:
            return redirect(url_for('returning_participant', study_id=study_id))
        return render_template('participants/join.html', form=form, study=Study.query.get_or_404(study_id))

    # No pessimistic locking required
    study = Study.query.get_or_404(study_id)
    
    # The name comes from the participant's own id, assigned by the database on insert: two people
    # joining at the same moment can no longer get the same name (before: max(id) + 1, read first).
    participant = Participant(
        name='user-new',
        created_at=datetime.now(),
        password=random.randint(1000, 9999)
    )
    participant.studies.append(study)
    db.session.add(participant)
    db.session.flush()
    participant.name = 'user' + str(participant.id)
    db.session.commit()
    
    # --- NEW: Track the "Participant Joined" Milestone Event ---
    # Note: user_id is left blank because participants are anonymous, but we link the study_id!
    db.session.add(AnalyticsEvent(event_type='participant_joined', study_id=study.id))
    db.session.commit()

    remember_participant(participant)
    return redirect(url_for('participant', id=participant.id))

@app.route('/study/<study_id>/participant/returning', methods=["GET", "POST"])
@app.route('/returning/<study_id>', methods=["GET", "POST"])
def returning_participant(study_id):
    """
    Authenticates a returning user via explicit credentials to restore past tracking sessions.

    Args:
        study_id (str): Unique primary identifier of the targeted active Study.

    Returns:
        Response: Forwarding routing rules to ongoing assessment loops or retry panels.
    """
    logout_user()
    form = ParticipantLogInForm()

    if form.is_submitted():
        study = db.get_or_404(Study, study_id)
        # Older data can have two participants with the same name (see join): take the one whose code fits.
        candidates = Participant.query.filter(Participant.name == (form.username.data or '').strip()).order_by(Participant.id).all()
        code = str(form.password.data or '').strip()
        participant = next((p for p in candidates if str(p.password) == code), candidates[0] if candidates else None)
        result = check_code(participant, form.password.data)

        if result == 'ok':
            if study not in participant.studies:
                participant.studies.append(study)
                db.session.commit()
            remember_participant(participant)
            flash('Welcome back, ' + escape(participant.name), 'success')
            return redirect(url_for('assessments', participant_id=participant.id, study_id=study.id))
        elif result == 'locked':
            flash('Too many wrong codes. Please wait 15 minutes and try again.', 'danger')
        else:
            # same message for unknown names and wrong codes: names cannot be probed
            flash('User name or code is incorrect.', 'danger')

    return render_template('participants/returning.html', form=form)


@app.route('/participant/<id>/<code>/resume')
@app.route('/resume/<id>/<code>')
def resume(id, code):
    """
    Restores sessions using secure authenticated quick-access signature link parameters.

    Args:
        id (str): Unique primary key identifier of the restoring Participant.
        code (str): Plain-text access code key mapped to user password records.

    Returns:
        Response: Redirect routing leading safely back onto matching cockpit setups.
    """
    logout_user()
    try:
        participant = db.session.get(Participant, int(id))
    except (TypeError, ValueError):
        participant = None
    result = check_code(participant, code)
    if result == 'ok':
        remember_participant(participant)
        flash('Welcome back!', 'success')
        return redirect(url_for('participant', id=participant.id))
    if result == 'locked':
        flash('Too many wrong codes. Please wait 15 minutes and try again.', 'danger')
    else:
        flash('This link is not valid.', 'danger')
    return redirect(url_for('security.login'))


@app.route('/participant/<id>/delete', methods=["POST"])
@login_required
def delete_participant(id):
    """
    Deletes a participant profile along with all associated manual answer records.

    Only researchers who can access every study the participant belongs to
    (or a super admin) may delete them, since answers of all those studies
    are removed. POST only, so the action is CSRF-protected.

    Args:
        id (str): Unique primary key identifier of the target Participant record.

    Returns:
        Response: Redirect routing rules returning back onto central tracking dashboards.
    """
    participant = Participant.query.get(id)

    if participant and not all(can_access_study(s) for s in participant.studies):
        abort(403)

    if participant:
        Answer.query.filter_by(participant_id=id).delete()
        ParticipantLoginFailure.query.filter_by(participant_id=participant.id).delete()
        db.session.delete(participant)
        db.session.commit()
        flash('Participant deleted', 'success')
    else:
        flash('Participant not found', 'danger')
        
    return redirect(url_for('dashboard'))