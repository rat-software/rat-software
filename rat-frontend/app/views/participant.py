"""
Participant module for the RAT application.

This module handles participant workflow loops, including generation metrics 
for researcher dashboards, individual task completion stats for participant 
landing panels, concurrent signup pipelines, and session recovery routes.
"""

from .. import app, db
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
    info = []
    questions_count = len(study.questions) or 1

    # All numbers are computed with one grouped query for the whole study instead of
    # several queries per participant (the page took ~1 s per 30 participants).
    if study.group_by_query:
        query_id = func.coalesce(Result.query_id, ResultAi.query_id, ResultChatbot.query_id, Serp.query_id,
                                 ResultAiSource.query_id, ResultImage.query_id)
        rows = (db.session.query(Answer.participant_id, query_id,
                                 func.max(case((Answer.status == 0, 1), else_=0)))
                .outerjoin(Result, Result.id == Answer.result_id)
                .outerjoin(ResultAi, ResultAi.id == Answer.result_ai_id)
                .outerjoin(ResultChatbot, ResultChatbot.id == Answer.result_chatbot_id)
                .outerjoin(Serp, Serp.id == Answer.result_serp_id)
                .outerjoin(ResultAiSource, ResultAiSource.id == Answer.result_ai_source_id)
                .outerjoin(ResultImage, ResultImage.id == Answer.result_image_id)
                .filter(Answer.study_id == study.id)
                .group_by(Answer.participant_id, query_id)
                .all())
        queries_by_participant = {}
        for pid, q_id, has_open in rows:
            if q_id is None:
                continue
            seen, open_ = queries_by_participant.setdefault(pid, (set(), set()))
            seen.add(q_id)
            if has_open:
                open_.add(q_id)
        total_study_queries = db.session.query(Query.id).filter_by(study_id=study.id).count()
    else:
        status_counts = {}
        for pid, status, n in (db.session.query(Answer.participant_id, Answer.status, func.count(Answer.id))
                               .filter(Answer.study_id == study.id)
                               .group_by(Answer.participant_id, Answer.status).all()):
            status_counts[(pid, status)] = n

    for participant in study.participants:
        if study.group_by_query:
            seen_queries, open_queries = queries_by_participant.get(participant.id, (set(), set()))

            closed_count = len(seen_queries) - len(open_queries)
            skipped_count = 0

            has_more_queries = total_study_queries > len(seen_queries)
            
            if (study.max_queries_per_participant or 0) > 0:
                all_count = study.max_queries_per_participant
                # Prevent target from being larger than what exists
                if all_count > total_study_queries:
                    all_count = total_study_queries
            else:
                # Only add +1 to the target if there is actually another query left in the database
                all_count = len(seen_queries) + (1 if len(open_queries) == 0 and has_more_queries else 0)
                
            open_count = all_count - closed_count
            if open_count < 0: open_count = 0
            
        else:
            closed_count = status_counts.get((participant.id, 1), 0) // questions_count
            skipped_count = status_counts.get((participant.id, 2), 0) // questions_count
            finished_count = closed_count + skipped_count
            open_ans_count = status_counts.get((participant.id, 0), 0) // questions_count

            if study.limit_per_participant and (study.max_results_per_participant or 0) > 0:
                all_count = study.max_results_per_participant
                if finished_count > all_count: all_count = finished_count
            else:
                all_count = finished_count + open_ans_count
                if open_ans_count == 0:
                    all_count = finished_count + 1

            open_count = all_count - finished_count
            if open_count < 0: open_count = 0

        info.append([participant, all_count, open_count, closed_count, skipped_count])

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
        questions_count = len(study.questions)
        if questions_count == 0:
            info.append([study.id, 0, 0, 0, 0])
            continue

        allowed_types = [t.strip().lower() for t in study.assessable_result_types_text.split(',')] if study.assessable_result_types_text else []

        if study.group_by_query and study.limit_by_query:
            # DASHBOARD ZÄHLT QUERIES
            all_ans = db.session.query(Answer).filter(Answer.participant_id == participant.id, Answer.study_id == study.id).all()
            seen_queries = set()
            open_queries = set()
            for ans in all_ans:
                q_id = None
                if ans.result_id and ans.result.query_id: q_id = ans.result.query_id
                elif ans.result_ai_id and ans.result_ai.query_id: q_id = ans.result_ai.query_id
                elif ans.result_chatbot_id and ans.result_chatbot.query_id: q_id = ans.result_chatbot.query_id
                elif ans.result_serp_id and ans.result_serp.query_id: q_id = ans.result_serp.query_id
                elif ans.result_ai_source_id and ans.result_ai_source.query_id: q_id = ans.result_ai_source.query_id
                elif ans.result_image_id and ans.result_image.query_id: q_id = ans.result_image.query_id
                if q_id:
                    seen_queries.add(q_id)
                    if ans.status == 0: open_queries.add(q_id)
            
            closed_count = len(seen_queries) - len(open_queries)
            skipped_count = 0 
            
            # Count actual queries in DB
            total_study_queries = db.session.query(Query.id).filter_by(study_id=study.id).count()
            has_more_queries = total_study_queries > len(seen_queries)
            
            if (study.max_queries_per_participant or 0) > 0:
                all_count = study.max_queries_per_participant
                # Prevent target from exceeding available queries
                if all_count > total_study_queries:
                    all_count = total_study_queries
            else:
                all_count = len(seen_queries) + (1 if len(open_queries) == 0 and has_more_queries else 0)
                
            open_count = all_count - closed_count
            if open_count < 0: open_count = 0
            
            info.append([study.id, all_count, open_count, closed_count, skipped_count])
            
        else:
            # DASHBOARD ZÄHLT ITEMS
            base_query = db.session.query(Answer).filter(Answer.participant_id == participant.id, Answer.study_id == study.id)
            
            closed_count = (base_query.filter(Answer.status == 1).count() // questions_count)
            skipped_count = (base_query.filter(Answer.status == 2).count() // questions_count)
            finished_count = closed_count + skipped_count
            open_ans_count = (base_query.filter(Answer.status == 0).count() // questions_count)

            # COUNT HOW MANY VALID ITEMS EXIST IN THE STUDY
            total_valid_items = 0
            
            # Helper for ranges
            ranges = RangeStudy.query.filter_by(study=study.id).all()
            
            if 'organic' in allowed_types:
                q = db.session.query(Result).filter_by(study_id=study.id)
                if not study.live_link_mode and not study.assess_failed:
                    q = q.join(ResultSource).filter(ResultSource.progress == 1)
                if study.result_count: 
                    q = q.filter(Result.position <= study.result_count)
                if ranges: 
                    q = q.filter(or_(*[and_(Result.position >= r.range_start, Result.position <= r.range_end) for r in ranges]))
                total_valid_items += q.count()
                
            if 'ai_overview' in allowed_types or 'ai overview' in allowed_types:
                total_valid_items += db.session.query(ResultAi).filter_by(study_id=study.id).count()
                
            if 'chatbot' in allowed_types:
                total_valid_items += db.session.query(ResultChatbot).filter_by(study_id=study.id).count()
                
            if 'serp' in allowed_types:
                total_valid_items += db.session.query(Serp).filter_by(study_id=study.id).count()
                
            if 'ai_source' in allowed_types:
                q = db.session.query(ResultAiSource).filter_by(study_id=study.id)
                if not study.live_link_mode and not study.assess_failed:
                    q = q.filter(ResultAiSource.progress == 1)
                if study.result_count: 
                    q = q.filter(ResultAiSource.position <= study.result_count)
                if ranges: 
                    q = q.filter(or_(*[and_(ResultAiSource.position >= r.range_start, ResultAiSource.position <= r.range_end) for r in ranges]))
                total_valid_items += q.count()
                
            if 'image' in allowed_types or 'image result' in allowed_types:
                q = db.session.query(ResultImage).filter_by(study_id=study.id)
                if not study.live_link_mode and not study.assess_failed:
                    q = q.filter(ResultImage.progress == 1)
                if study.result_count: 
                    q = q.filter(ResultImage.position <= study.result_count)
                if ranges: 
                    q = q.filter(or_(*[and_(ResultImage.position >= r.range_start, ResultImage.position <= r.range_end) for r in ranges]))
                total_valid_items += q.count()

            has_more_items = total_valid_items > finished_count

            if study.limit_per_participant and (study.max_results_per_participant or 0) > 0:
                all_count = study.max_results_per_participant
                # Prevent target from exceeding available items
                if all_count > total_valid_items: 
                    all_count = total_valid_items
                if finished_count > all_count: 
                    all_count = finished_count
            else:
                all_count = finished_count + open_ans_count
                # Only add +1 if there are actually unassigned items left in the database
                if open_ans_count == 0 and has_more_items:
                    all_count = finished_count + 1 

            open_count = all_count - finished_count
            if open_count < 0: open_count = 0

            info.append([study.id, all_count, open_count, closed_count, skipped_count])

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
        return render_template('participants/join.html', form=form)

    # No pessimistic locking required
    study = Study.query.get_or_404(study_id)
    
    # Generate new unique participant parameters
    max_id = db.session.query(func.max(Participant.id)).scalar() or 0
    participant = Participant(
        name='user' + str(max_id + 1),
        created_at=datetime.now(),
        password=random.randint(1000, 9999)
    )
    participant.studies.append(study)
    db.session.add(participant)

    # Directly commit data transactions without temporary placeholders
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
        participant = Participant.query.filter(Participant.name == (form.username.data or '').strip()).first()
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