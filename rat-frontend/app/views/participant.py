"""
Participant module for the RAT application.

This module handles participant workflow loops, including generation metrics 
for researcher dashboards, individual task completion stats for participant 
landing panels, concurrent signup pipelines, and session recovery routes.
"""

from .. import app, db
from ..utils import assignment
from ..utils.panels import panel_identity
from ..utils.i18n import set_language, tr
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
from flask_login import logout_user, current_user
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
    from ..utils.quality import participant_quality, FAST_SHARE, SAME_SHARE, MIN_ITEMS
    quality, study_median = participant_quality(study)
    info = []
    for participant in sorted(study.participants, key=lambda p: p.id):
        n = assignment.summary(study, rows.get(participant.id, {}), totals)
        info.append([participant, n['all'], n['open'], n['closed'], n['skipped'], quality.get(participant.id, {})])
    has_panel = any(p.external_id for p in study.participants)
    thresholds = {'fast_share': round(FAST_SHARE * 100), 'same_share': round(SAME_SHARE * 100), 'min_items': MIN_ITEMS}
    return render_template('participants/participants.html', study=study, info=info, study_median=study_median,
                           has_panel=has_panel, thresholds=thresholds)


@app.route('/study/<id>/participants/<int:participant_id>/exclusion', methods=['POST'])
@login_required
@study_access_required()
def participant_exclusion(id, participant_id):
    """Exclude a participant (quality) or include them again. Their answers are kept either way."""
    study = Study.query.get_or_404(id)
    participant = Participant.query.get_or_404(participant_id)
    if study not in participant.studies:
        abort(404)
    if request.form.get('action') == 'include':
        participant.excluded, participant.exclusion_reason = False, None
        flash(f'{participant.name} is included again.', 'success')
    else:
        participant.excluded = True
        participant.exclusion_reason = (request.form.get('reason') or 'excluded by researcher').strip()[:255]
        flash(f'{participant.name} is excluded ({participant.exclusion_reason}). The answers are kept and marked '
              f'in the export; they no longer count for the distribution of items and for agreement.', 'success')
    db.session.commit()
    return redirect(url_for('participants', id=study.id))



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
    if participant.studies:
        set_language(participant.studies[-1])
    base = request.url_root
    form = ConfirmationForm()
    
    info = []
    for study in participant.studies:
        if not study.questions:
            info.append([study.id, 0, 0, 0, 0, study.participant_title or study.name, ''])
            continue
        n = assignment.summary(study, assignment.participant_progress(study, participant),
                               assignment.assessable_totals(study))
        info.append([study.id, n["all"], n["open"], n["closed"], n["skipped"], study.participant_title or study.name,
                     'search queries completed' if study.group_by_query else 'results completed'])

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
    study = Study.query.get_or_404(study_id)
    set_language(study)
    if study.status == 4:
        return render_template('participants/ended.html', study=study)
    # Not ready yet (no questions or nothing to assess): nobody is registered, nothing is stored
    if not assignment.open_for_participants(study):
        return render_template('participants/not_open.html', study=study)

    gate = phone_gate(study)
    if gate is not None:
        return gate

    form = JoinForm()
    form.new.label.text, form.returning.label.text = tr('Start the study'), tr('I have taken part before')
    consent = request.form.get('consent') if request.method == 'POST' else None
    if consent == 'no':
        return render_template('surveys/consent.html', study=study, participant=None, declined=True, form=form)

    # Link from an online panel (?PROLIFIC_PID=... etc.): no choice page, the same panel id continues
    # as the same participant, straight into the study (app/utils/panels.py)
    panel = panel_identity(request.args)
    if panel:
        external_id, source, params = panel
        participant = (Participant.query.filter(Participant.external_id == external_id,
                                                Participant.studies.any(Study.id == study.id))
                       .order_by(Participant.id).first())
        if participant is None:
            # consent first: a participant is only stored after agreeing
            if study.consent_text and consent != 'yes':
                return render_template('surveys/consent.html', study=study, participant=None, declined=False, form=form)
            participant = _create_participant(study, external_id=external_id, external_source=source, url_params=params,
                                              consent_at=datetime.now() if study.consent_text else None)
        logout_user()
        remember_participant(participant)
        return redirect(url_for('assessment', participant_id=participant.id, study_id=study.id))

    if consent == 'yes' and study.consent_text:
        starting = True
    else:
        if not form.is_submitted() or not form.new.data:
            if form.is_submitted() and form.returning.data:
                return redirect(url_for('returning_participant', study_id=study_id))
            # a signed-in researcher opening their own link: starting here signs them out, so say so first
            return render_template('participants/join.html', form=form, study=study,
                                   researcher=current_user.is_authenticated)
        if study.consent_text:
            return render_template('surveys/consent.html', study=study, participant=None, declined=False, form=form)
        starting = True

    if starting:
        participant = _create_participant(study, consent_at=datetime.now() if study.consent_text else None)
        logout_user()
        remember_participant(participant)
        return redirect(url_for('participant', id=participant.id))


# Shorter side of the screen below which a device counts as a phone (CSS pixels). Phones are about 360-430 px wide,
# small tablets 600 px and more. The window width is not used: a narrow window on a laptop is no phone.
PHONE_SCREEN = 600


def phone_gate(study):
    """
    Studies are made for a computer or tablet: on a phone the pages and screenshots cannot be shown well enough to
    assess them, and answers from phones would not be comparable. The screen size is only known in the browser:
    the first visit gets a page that adds ?rat_screen=<shorter side in px> to the address (participants/
    device_check.html). A phone then gets a page with the link to copy, and nobody is registered. Returns that
    page, or None to go on. Without JavaScript (rat_screen=nojs) participants go on.
    """
    screen = request.args.get('rat_screen')
    if screen is None:
        if request.method != 'GET':
            return None                                  # forms of the join page: it was checked when it was opened
        args = request.args.to_dict(flat=False)
        args['rat_screen'] = ['nojs']
        return render_template('participants/device_check.html', study=study,
                               nojs_url=url_for(request.endpoint, **request.view_args, **args))
    if screen.isdigit() and int(screen) < PHONE_SCREEN:
        args = {k: v for k, v in request.args.to_dict(flat=False).items() if k != 'rat_screen'}
        link = url_for(request.endpoint, _external=True, **request.view_args, **args)
        return render_template('participants/phone.html', study=study, link=link)
    return None


def _create_participant(study, **fields):
    # The name comes from the participant's own id, assigned by the database on insert: two people
    # joining at the same moment can no longer get the same name (before: max(id) + 1, read first).
    participant = Participant(name='user-new', created_at=datetime.now(), password=random.randint(1000, 9999), **fields)
    participant.studies.append(study)
    db.session.add(participant)
    db.session.flush()
    participant.name = 'user' + str(participant.id)
    # user_id stays empty because participants are anonymous; the study is linked
    db.session.add(AnalyticsEvent(event_type='participant_joined', study_id=study.id))
    db.session.commit()
    return participant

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
    form = ParticipantLogInForm()
    study_obj = db.session.get(Study, study_id)
    set_language(study_obj)
    gate = phone_gate(study_obj) if study_obj is not None else None   # continuing on a phone: the link to copy
    if gate is not None:
        return gate
    form.username.label.text, form.password.label.text, form.submit.label.text = tr('Username'), tr('Code'), tr('Log in')

    if form.is_submitted():
        study = db.get_or_404(Study, study_id)
        # Older data can have two participants with the same name (see join): take the one whose code fits.
        name = ''.join((form.username.data or '').split()).lower()      # phones capitalise and add spaces
        # name and code belong to one study: only participants of this study can log in here
        # (someone taking part in another study gets their own name and code there)
        candidates = (Participant.query.filter(func.lower(Participant.name) == name,
                                               Participant.studies.any(Study.id == study.id))
                      .order_by(Participant.id).all())
        code = str(form.password.data or '').strip()
        participant = next((p for p in candidates if str(p.password) == code), candidates[0] if candidates else None)
        result = check_code(participant, form.password.data)

        if result == 'ok':
            logout_user()
            remember_participant(participant)
            flash(tr('Welcome back, ') + escape(participant.name), 'success')
            return redirect(url_for('assessments', participant_id=participant.id, study_id=study.id))
        elif result == 'locked':
            flash(tr('Too many wrong codes. Please wait 15 minutes and try again.'), 'danger')
        else:
            # same message for unknown names and wrong codes: names cannot be probed
            flash(tr('User name or code is incorrect.'), 'danger')

    return render_template('participants/returning.html', form=form, study=study_obj,
                           researcher=current_user.is_authenticated)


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
        flash(tr('Welcome back!'), 'success')
        return redirect(url_for('participant', id=participant.id))
    if result == 'locked':
        flash(tr('Too many wrong codes. Please wait 15 minutes and try again.'), 'danger')
    else:
        flash(tr('This link is not valid.'), 'danger')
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

    back = request.form.get('study_id')
    if participant:
        name = participant.name
        Answer.query.filter_by(participant_id=id).delete()
        ParticipantLoginFailure.query.filter_by(participant_id=participant.id).delete()
        participant.studies.clear()
        db.session.delete(participant)
        db.session.commit()
        flash(f'{name} and all of their answers and survey answers were deleted.', 'success')
    else:
        flash('Participant not found', 'danger')
    if back and str(back).isdigit():
        return redirect(url_for('participants', id=int(back)))
    return redirect(url_for('dashboard'))