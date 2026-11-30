"""
Assessment module for the RAT application.

This module handles participant-facing tasks, including onboarding screens, 
pre- and post-study surveys, progress tracking dashboards, and the core 
evaluation loop that assigns and updates answers for standard organic text 
results, SERP views, chatbot responses, AI summaries, and Image results.
"""

from app.views.question import questions

from .. import app, db, csrf
from ..utils.access import study_access_required, study_id_of_serp
from ..utils.participant_session import participant_required
from ..utils import assignment
from ..utils.assignment import duplicates_per_device
from ..utils.i18n import set_language, tr
from flask_security import login_required
from ..models import Study, Participant, Answer, Question, Result, ResultAi, ResultChatbot, ResultSource, Serp, RangeStudy, Query, ResultType, ResultAiSource, ResultImage
from flask import render_template, flash, redirect, url_for, request
from flask_login import logout_user
from datetime import datetime
from sqlalchemy.orm import joinedload
from sqlalchemy import func, or_, and_
from flask_wtf import FlaskForm
from ..helpers import clean_filter_string
from flask import current_app

import os
import zipfile
import io
import json
from flask import send_file
import random
from werkzeug.utils import secure_filename
from itsdangerous import URLSafeSerializer, BadSignature
import time 

def get_signed_storage_url(file_path, file_type='screenshot'):
    """
    Generates a cryptographically signed and timed token URL to fetch storage server files.

    Args:
        file_path (str): Relative or absolute target file path inside the storage repository.
        file_type (str): Category type designation (e.g., 'screenshot' or 'code'). Defaults to 'screenshot'.

    Returns:
        str: Fully qualified storage request destination combined with the security ticket parameter.
    """
    api_key = current_app.config.get('API_UPLOAD_KEY')
    base_url = current_app.config.get('STORAGE_BASE_URL')
    
    serializer = URLSafeSerializer(api_key)
    expires_at = int(time.time()) + 300
    ticket = serializer.dumps({'filename': file_path, 'expires_at': expires_at}, salt='source-view')
    
    return f"{base_url}/view/{file_path}/{file_type}?ticket={ticket}"


@app.context_processor
def inject_storage_urls():
    """
    Flask context processor to make storage URL signing available globally across all Jinja templates.
    """
    return dict(get_storage_url=get_signed_storage_url, page_captures=page_captures)

@app.route('/study/<study_id>/assessments/<participant_id>', methods=["GET", "POST"])
@participant_required()
def assessments(study_id, participant_id):
    """
    Renders the central progress status panel and completion dashboard for a participant.
    """
    logout_user()
    study = Study.query.get_or_404(study_id)
    participant = Participant.query.get_or_404(participant_id)
    set_language(study)

    # same numbers as on the researcher's participant list (app/utils/assignment.py summary)
    n = assignment.summary(study, assignment.participant_progress(study, participant), assignment.assessable_totals(study))
    answers_all = max(n['all'], 1)
    answers_closed = n['closed'] + n['skipped']
    # finished: nothing open and nothing left to assign (limit reached, everything rated, or the
    # ratings-per-item target met), and the post-survey answered if there is one. Only then the
    # panel completion link is shown (it pays the participant).
    post_needed = bool(study.post_survey_json and study.post_survey_json.strip() not in ('', '[]'))
    post_done = str(study.id) in json.loads(participant.post_survey_answers or '{}') if post_needed else True
    finished = post_done and not assignment.has_more(study, participant)
    if finished:
        # nothing more to do, even if fewer than the limit (e.g. every item already has enough ratings)
        answers_all = max(answers_closed, 1)
    pct = min(100, round(100 * answers_closed / answers_all))

    from ..utils.panels import completion_label
    return render_template('assessments/assessments.html',
                           study=study,
                           participant=participant,
                           answers_all=answers_all,
                           answers_closed=answers_closed,
                           pct=pct, finished=finished and answers_closed > 0,
                           nothing_to_do=finished and answers_closed == 0, unit=n['unit'],
                           panel_url=study.panel_completion_url if finished else None,
                           panel_label=completion_label(study))

# ==========================================================
# --- MAIN TASK LOOP (ROUTING) ---
# ==========================================================
@app.route('/assessment/<participant_id>/<study_id>', methods=["GET", "POST"])
@participant_required()
def assessment(participant_id, study_id):
    logout_user()
    participant = Participant.query.get_or_404(participant_id)
    study = Study.query.get_or_404(study_id)
    db.session.expire_all()
    set_language(study)
    if study.status == 4:                       # archived: no more answers (see "Archive study")
        return render_template('participants/ended.html', study=study)

    # --- CONSENT: before anything else, if the study asks for it ---
    if study.consent_text and participant.consent_at is None:
        if request.method == 'POST' and request.form.get('consent') == 'yes':
            participant.consent_at = datetime.now()
            db.session.commit()
            return redirect(url_for('assessment', participant_id=participant.id, study_id=study.id))
        if request.method == 'POST' and request.form.get('consent') == 'no':
            return render_template('surveys/consent.html', study=study, participant=participant, declined=True,
                                   form=FlaskForm())
        return render_template('surveys/consent.html', study=study, participant=participant, declined=False,
                               form=FlaskForm())

    # --- ONBOARDING & PRE-SURVEY INTERCEPTION ---
    total_answers = Answer.query.filter_by(participant_id=participant.id, study_id=study.id).count()
    
    pre_answers_dict = {}
    if participant.pre_survey_answers:
        try: pre_answers_dict = json.loads(participant.pre_survey_answers)
        except: pass
    
    has_pre_answers = str(study.id) in pre_answers_dict
    
    # The welcome text is on the start page (join.html). Participants from a panel link go straight into the
    # study and never see that page: they get the welcome text here once.
    if (study.show_description_after_join and participant.external_id and not has_pre_answers
            and total_answers == 0):
        if not request.args.get('seen_welcome'):
            next_url = url_for('assessment', participant_id=participant.id, study_id=study.id, seen_welcome=1)
            return render_template('surveys/welcome.html', study=study, participant=participant, next_url=next_url)

    if study.pre_survey_json and study.pre_survey_json.strip() not in ['', '[]']:
        if not has_pre_answers:
            return redirect(url_for('dynamic_survey', study_id=study.id, survey_type='pre', participant_id=participant.id))

    # --- OPEN ITEMS: still assessable under the current settings? (app/utils/assignment.py) ---
    rules = assignment.StudyRules(study)
    valid_answers, invalid_open_answers = assignment.check_open_answers(study, participant, rules)

    # Items that are no longer assessable (settings changed mid-study) are removed, so they do not
    # count against the participant's limits. Assignment uses the same rule, so they do not come back.
    if invalid_open_answers:
        for ans in invalid_open_answers:
            db.session.delete(ans)
        db.session.commit()

    # --- GET NEXT ANSWER ---
    next_answer = valid_answers[0] if valid_answers else None

    if not next_answer:
        if assignment.assign_next(study, participant, rules):
            return redirect(url_for('assessment', participant_id=participant_id, study_id=study_id))

        if study.post_survey_json and study.post_survey_json.strip() not in ['', '[]']:
            post_answers_dict = {}
            if participant.post_survey_answers:
                try: post_answers_dict = json.loads(participant.post_survey_answers)
                except: pass
            if str(study.id) not in post_answers_dict: return redirect(url_for('dynamic_survey', study_id=study.id, survey_type='post', participant_id=participant.id))
        return redirect(url_for("assessments", participant_id=participant.id, study_id=study.id))

    task_item, task_type, answers_for_item, answers_to_update = None, None, [], []
    
    if next_answer.result_id:
        task_type = 'result'
        task_item = db.session.get(Result, next_answer.result_id)
        if task_item:
            q_obj = getattr(task_item, 'query_', None)
            all_duplicate_result_ids = set()
            
            if task_item.normalized_url:
                same = Result.query.filter(
                    Result.study_id == study_id,
                    Result.normalized_url == task_item.normalized_url,
                    Result.id != task_item.id
                )
                if not study.global_duplicate_filtering:
                    same = same.filter(Result.query_id == task_item.query_id)
                if duplicates_per_device(study):          # a phone page and a desktop page are not the same page
                    same = same.filter(Result.device == (task_item.device or 'desktop'))
                duplicates = same.all()
                    
                all_duplicate_result_ids = {d.id for d in duplicates}
                
            has_source = (task_item.sources and task_item.sources[0] and task_item.sources[0].file_path)
            if not has_source and not study.assess_failed and not study.live_link_mode:
                target_skip_ids = all_duplicate_result_ids.union({task_item.id})
                if target_skip_ids:
                    answers_to_skip = db.session.query(Answer).filter(
                        Answer.participant_id == participant.id, 
                        Answer.result_id.in_(target_skip_ids)
                    ).all()
                    for answer in answers_to_skip: 
                        answer.status = 2
                        answer.created_at = datetime.now()
                    db.session.commit()
                return redirect(url_for('assessment', participant_id=participant_id, study_id=study_id))
                
            answers_for_item = db.session.query(Answer).filter(Answer.result_id == task_item.id, Answer.participant_id == participant.id).join(Question).options(joinedload(Answer.question)).order_by(Question.position).all()
            target_ids = all_duplicate_result_ids.union({task_item.id})
            answers_to_update = db.session.query(Answer).filter(Answer.participant_id == participant.id, Answer.result_id.in_(target_ids)).all() if target_ids else answers_for_item
            
    elif next_answer.result_ai_id:
        task_type = 'result_ai'
        task_item = db.session.query(ResultAi).options(joinedload(ResultAi.sources)).get(next_answer.result_ai_id)
        if task_item:
            answers_for_item = db.session.query(Answer).filter(Answer.result_ai_id == task_item.id, Answer.participant_id == participant.id).join(Question).options(joinedload(Answer.question)).order_by(Question.position).all()
            answers_to_update = answers_for_item
            
    elif next_answer.result_chatbot_id:
        task_type = 'result_chatbot'
        task_item = db.session.get(ResultChatbot, next_answer.result_chatbot_id)
        if task_item:
            answers_for_item = db.session.query(Answer).filter(Answer.result_chatbot_id == task_item.id, Answer.participant_id == participant.id).join(Question).options(joinedload(Answer.question)).order_by(Question.position).all()
            answers_to_update = answers_for_item
            
    elif next_answer.result_serp_id:
        task_type = 'serp'
        task_item = db.session.get(Serp, next_answer.result_serp_id)
        if task_item:
            if not task_item.file_path and not study.assess_failed and not study.live_link_mode:
                next_answer.status = 2
                next_answer.created_at = datetime.now()
                db.session.commit()
                return redirect(url_for('assessment', participant_id=participant_id, study_id=study_id))
            answers_for_item = db.session.query(Answer).filter(Answer.result_serp_id == task_item.id, Answer.participant_id == participant.id).join(Question).options(joinedload(Answer.question)).order_by(Question.position).all()
            answers_to_update = answers_for_item        
            
    elif next_answer.result_ai_source_id:
        task_type = 'result_ai_source'
        task_item = db.session.get(ResultAiSource, next_answer.result_ai_source_id)
        if task_item:
            
            # Identify duplicates for reactive submission/skipping
            all_duplicate_ids = set()
            if task_item.url:
                same = ResultAiSource.query.filter(ResultAiSource.study_id == study_id, ResultAiSource.url == task_item.url, ResultAiSource.id != task_item.id)
                if not study.global_duplicate_filtering:
                    same = same.filter(ResultAiSource.query_id == task_item.query_id)
                if duplicates_per_device(study):
                    same = same.filter(ResultAiSource.device == (task_item.device or 'desktop'))
                duplicates = same.all()
                all_duplicate_ids = {d.id for d in duplicates}

            if task_item.progress != 1 and not study.assess_failed and not study.live_link_mode:
                target_skip_ids = all_duplicate_ids.union({task_item.id})
                if target_skip_ids:
                    answers_to_skip = db.session.query(Answer).filter(
                        Answer.participant_id == participant.id, 
                        Answer.result_ai_source_id.in_(target_skip_ids)
                    ).all()
                    for answer in answers_to_skip: 
                        answer.status = 2
                        answer.created_at = datetime.now()
                    db.session.commit()
                return redirect(url_for('assessment', participant_id=participant_id, study_id=study_id))
                
            answers_for_item = db.session.query(Answer).filter(Answer.result_ai_source_id == task_item.id, Answer.participant_id == participant.id).join(Question).options(joinedload(Answer.question)).order_by(Question.position).all()
            target_ids = all_duplicate_ids.union({task_item.id})
            answers_to_update = db.session.query(Answer).filter(Answer.participant_id == participant.id, Answer.result_ai_source_id.in_(target_ids)).all() if target_ids else answers_for_item         
            
    elif next_answer.result_image_id:
        task_type = 'result_image'
        task_item = db.session.query(ResultImage).options(joinedload(ResultImage.source)).get(next_answer.result_image_id)
        if task_item:
            
            # Identify duplicates for reactive submission/skipping
            all_duplicate_ids = set()
            if task_item.image_url:
                if study.global_duplicate_filtering:
                    duplicates = ResultImage.query.filter(ResultImage.study_id == study_id, ResultImage.image_url == task_item.image_url, ResultImage.id != task_item.id).all()
                else:
                    duplicates = ResultImage.query.filter(ResultImage.study_id == study_id, ResultImage.query_id == task_item.query_id, ResultImage.image_url == task_item.image_url, ResultImage.id != task_item.id).all()
                all_duplicate_ids = {d.id for d in duplicates}
                
            if task_item.progress != 1 and not study.assess_failed and not study.live_link_mode:
                target_skip_ids = all_duplicate_ids.union({task_item.id})
                if target_skip_ids:
                    answers_to_skip = db.session.query(Answer).filter(
                        Answer.participant_id == participant.id, 
                        Answer.result_image_id.in_(target_skip_ids)
                    ).all()
                    for answer in answers_to_skip: 
                        answer.status = 2
                        answer.created_at = datetime.now()
                    db.session.commit()
                return redirect(url_for('assessment', participant_id=participant_id, study_id=study_id))
                
            answers_for_item = db.session.query(Answer).filter(Answer.result_image_id == task_item.id, Answer.participant_id == participant.id).join(Question).options(joinedload(Answer.question)).order_by(Question.position).all()
            target_ids = all_duplicate_ids.union({task_item.id})
            answers_to_update = db.session.query(Answer).filter(Answer.participant_id == participant.id, Answer.result_image_id.in_(target_ids)).all() if target_ids else answers_for_item
            
    if not task_item:
        next_answer.status = 2; db.session.commit()
        return redirect(url_for('assessment', participant_id=participant_id, study_id=study_id))

    # Progress over the whole participation (same numbers as the progress page and the researcher's list)
    progress = assignment.participant_progress(study, participant)
    n = assignment.summary(study, progress, assignment.assessable_totals(study, rules))
    new_query = False
    if study.group_by_query:
        active_query_id = getattr(task_item, 'query_id', None)
        in_query = [v for v in progress.values() if v['query'] == active_query_id]
        done_in_query = sum(1 for v in in_query if v['done'])
        current_q = min(max(len({v['query'] for v in progress.values()}), 1), max(n['all'], 1))
        query_info_text = tr('Search query {current} of {total} · result {item} of {items}', current=current_q,
                             total=max(n['all'], 1), item=min(done_in_query + 1, len(in_query)), items=len(in_query))
        closed_tasks_count, all_tasks_count = n['closed'], max(n['all'], 1)
        new_query = current_q > 1 and done_in_query == 0         # first result of the next search query
        # the bar shows the current search query, like the line above it ("result 2 of 6")
        share = done_in_query / len(in_query) if in_query else 0
    else:
        closed_tasks_count, all_tasks_count = n['closed'] + n['skipped'], max(n['all'], 1)
        query_info_text = tr('Result {current} of {total}', current=min(closed_tasks_count + 1, all_tasks_count),
                             total=all_tasks_count)
        share = closed_tasks_count / all_tasks_count
    pct = max(0, min(100, round(100 * share)))

    form = FlaskForm()
    if request.method == 'POST' and participant.screen_width is None:
        width = (request.form.get('screen_width') or '').strip()
        if width.isdigit() and 0 < int(width) < 20000:
            participant.screen_width = int(width)       # saved with the answers below
    if request.method == 'POST':
        submitted_values = {q.id: (",".join(request.form.getlist(f'question_{q.id}')) if q.questiontype.display == 'multiple_choice' else request.form.get(f'question_{q.id}', '')) for q in study.questions}
        if 'skip' in request.form:
            for answer in answers_to_update: answer.status = 2; answer.created_at = datetime.now()
            db.session.commit()
            return redirect(url_for('assessment', participant_id=participant_id, study_id=study_id))
        elif 'submit' in request.form:
            validation_ok, errors = True, {}
            for answer in answers_for_item:
                if answer.question.questiontype.display not in ['short_text', 'long_text'] and not submitted_values.get(answer.question_id):
                    validation_ok = False; errors[answer.question_id] = tr("Please answer this question.")
            if validation_ok:
                rt_map = {'result': 1, 'result_ai': 2, 'result_chatbot': 4, 'serp': 5, 'result_ai_source': 6, 'result_image': 7}
                shown = request.form.get('shown_device')
                for answer in answers_to_update:
                    answer.value = submitted_values.get(answer.question_id, ''); answer.status = 1; answer.created_at = datetime.now(); answer.resulttype = rt_map.get(task_type, 1)
                    # what was on the screen: a saved copy (desktop / mobile) or the live website ('live')
                    if shown in ('desktop', 'mobile', 'live'):
                        answer.shown_device = shown
                db.session.commit()
                return redirect(url_for('assessment', participant_id=participant_id, study_id=study_id))
            
            return render_template('assessments/assessment.html', form=form, answers=answers_for_item, task_item=task_item, task_type=task_type, all=all_tasks_count, closed=closed_tasks_count, pct=pct, show_urls=study.show_urls, study=study, errors=errors, submitted_data=request.form, query_info_text=query_info_text, new_query=new_query)

    return render_template('assessments/assessment.html', form=form, answers=answers_for_item, task_item=task_item, task_type=task_type, all=all_tasks_count, closed=closed_tasks_count, pct=pct, show_urls=study.show_urls, study=study, errors={}, submitted_data={}, query_info_text=query_info_text, new_query=new_query)

def page_captures(study, task_item, task_type):
    """
    Saved page(s) of a search result or AI source. Studies made for both devices that save both versions also get
    the second capture: the assessment page shows the one that fits the screen (phone below 768 px) and the answer
    records which one was seen (shown_device). The main capture is the version of the search device (a phone
    search: the phone page), so the desktop capture is put first when there are two.
    """
    if task_type == 'result':
        link = task_item.source_associations[0] if task_item.source_associations else None
        main, other = (link.source, link.source_mobile) if link else (None, None)
    elif task_type == 'result_ai_source':
        main, other = task_item.source, task_item.source_mobile
    else:
        return []

    def saved(source):
        return source is not None and source.progress == 1 and bool(source.file_path)
    captures = [main] if main is not None else []
    if (study.device == 'mixed' and saved(main) and saved(other)
            and (main.device or 'desktop') != (other.device or 'desktop')):
        captures.append(other)
        captures.sort(key=lambda c: (c.device or 'desktop') == 'mobile')
    return captures


@app.route('/serp_image/<int:id>')
@login_required
@study_access_required(resolve=study_id_of_serp)
def serp_image(id):
    serp = Serp.query.get_or_404(id)
    if not serp.file_path: return "No file", 404
    return redirect(get_signed_storage_url(serp.file_path, file_type='screenshot'))


def survey_title(survey_type):
    """Heading of the participant survey page, in the study language."""
    return tr('A few questions before you start') if survey_type == 'pre' else tr('A few questions to finish')

@app.route('/study/<study_id>/survey/<survey_type>/<participant_id>', methods=['GET', 'POST'])
@participant_required()
def dynamic_survey(study_id, survey_type, participant_id):
    logout_user()
    study = Study.query.get_or_404(study_id)
    participant = Participant.query.get_or_404(participant_id)
    set_language(study)
    if study.status == 4:
        return render_template('participants/ended.html', study=study)
    json_data = study.pre_survey_json if survey_type == 'pre' else study.post_survey_json
    questions = json.loads(json_data) if json_data else []
    if request.method == 'POST':
        submitted = {
            q['id']: request.form.getlist(q['id']) if q['type'] == 'multiple_choice' else request.form.get(q['id'], '') 
            for q in questions if q.get('type') != 'heading'
        }
        # required questions must be answered (also checked in the browser; sliders count only once moved)
        missing = [q['id'] for q in questions if q.get('mandatory') and q.get('type') != 'heading'
                   and not (submitted.get(q['id']) or '')]
        if missing:
            flash(tr('This field is required.'), 'danger')
            return render_template('surveys/survey.html', title=survey_title(survey_type), questions=questions,
                                   study=study)
        ans_dict = json.loads(participant.pre_survey_answers if survey_type == 'pre' else participant.post_survey_answers) if (participant.pre_survey_answers if survey_type == 'pre' else participant.post_survey_answers) else {}
        ans_dict[str(study.id)] = submitted
        if survey_type == 'pre': participant.pre_survey_answers = json.dumps(ans_dict)
        else: participant.post_survey_answers = json.dumps(ans_dict)
        db.session.commit()
        return redirect(url_for('assessment', participant_id=participant.id, study_id=study.id))
    return render_template('surveys/survey.html', title=survey_title(survey_type), questions=questions, study=study)

@app.route('/study/<study_id>/preview/survey/<survey_type>')
@login_required
@study_access_required(arg="study_id")
def preview_survey(study_id, survey_type):
    study = Study.query.get_or_404(study_id)
    set_language(study)                     # participant frame and language, as participants see it
    json_data = study.pre_survey_json if survey_type == 'pre' else study.post_survey_json
    questions = json.loads(json_data) if json_data else []
    
    return render_template('surveys/survey.html', 
                           title="[PRETEST PREVIEW] " + survey_title(survey_type), 
                           questions=questions, 
                           study=study, 
                           is_preview=True)

@app.route('/study/<study_id>/preview/assessment')
@login_required
@study_access_required(arg="study_id")
def preview_assessment(study_id):
    study = Study.query.get_or_404(study_id)
    set_language(study)                     # participant frame and language, as participants see it
    
    allowed_types = [t.strip().lower() for t in study.assessable_result_types_text.split(',')] if study.assessable_result_types_text else []
    
    preview_tasks = []
    
    if 'organic' in allowed_types:
        item = Result.query.filter_by(study_id=study.id).first()
        if item: preview_tasks.append((item, 'result'))
        
    if 'ai_overview' in allowed_types or 'ai overview' in allowed_types:
        item = ResultAi.query.filter_by(study_id=study.id).first()
        if item: preview_tasks.append((item, 'result_ai'))
        
    if 'chatbot' in allowed_types:
        item = ResultChatbot.query.filter_by(study_id=study.id).first()
        if item: preview_tasks.append((item, 'result_chatbot'))
        
    if 'serp' in allowed_types:
        item = Serp.query.filter_by(study_id=study.id).first()
        if item: preview_tasks.append((item, 'serp'))
        
    if 'ai_source' in allowed_types:
        item = ResultAiSource.query.filter_by(study_id=study.id).first()
        if item: preview_tasks.append((item, 'result_ai_source'))
        
    if 'image' in allowed_types or 'image result' in allowed_types:
        item = ResultImage.query.filter_by(study_id=study.id).first()
        if item: preview_tasks.append((item, 'result_image'))
        
    if not preview_tasks:
        # Fallback to whatever is available if no valid types or nothing found
        if Result.query.filter_by(study_id=study.id).first(): preview_tasks.append((Result.query.filter_by(study_id=study.id).first(), 'result'))
        elif ResultAi.query.filter_by(study_id=study.id).first(): preview_tasks.append((ResultAi.query.filter_by(study_id=study.id).first(), 'result_ai'))
        elif ResultChatbot.query.filter_by(study_id=study.id).first(): preview_tasks.append((ResultChatbot.query.filter_by(study_id=study.id).first(), 'result_chatbot'))
        elif Serp.query.filter_by(study_id=study.id).first(): preview_tasks.append((Serp.query.filter_by(study_id=study.id).first(), 'serp'))
        elif ResultAiSource.query.filter_by(study_id=study.id).first(): preview_tasks.append((ResultAiSource.query.filter_by(study_id=study.id).first(), 'result_ai_source'))
        elif ResultImage.query.filter_by(study_id=study.id).first(): preview_tasks.append((ResultImage.query.filter_by(study_id=study.id).first(), 'result_image'))
        
    if not preview_tasks:
        flash("To preview the assessment, you must first upload data.", "warning")
        return redirect(request.referrer or '/')

    first_task_item, first_task_type = preview_tasks[0]

    dummy_answers = []
    for q in study.questions:
        dummy_ans = Answer(question=q, question_id=q.id)
        dummy_answers.append(dummy_ans)
        
    form = FlaskForm()
    
    return render_template('assessments/assessment.html', 
                           form=form, answers=dummy_answers, 
                           task_item=first_task_item, task_type=first_task_type,
                           preview_tasks=preview_tasks,
                           all=1, closed=0, pct=0, 
                           show_urls=study.show_urls, study=study, 
                           errors={}, submitted_data={},
                           is_preview=True)

@app.route('/study/<study_id>/preview/welcome')
@login_required
@study_access_required(arg="study_id")
def preview_welcome(study_id):
    study = Study.query.get_or_404(study_id)
    set_language(study)                     # participant frame and language, as participants see it
    
    # Render the welcome page without a real participant and prevent redirecting
    return render_template('surveys/welcome.html', 
                           study=study, 
                           participant=None, 
                           next_url="#", 
                           is_preview=True)

@app.route('/study/<study_id>/preview/completed')
@login_required
@study_access_required(arg="study_id")
def preview_completed(study_id):
    study = Study.query.get_or_404(study_id)
    set_language(study)                     # participant frame and language, as participants see it
    
    # Simulate a 100% finished study to trigger the completion text
    return render_template('assessments/assessments.html', 
                           study=study, 
                           participant=None,
                           answers_all=1, 
                           answers_closed=1, 
                           pct=100,
                           is_preview=True, finished=True)

# ==========================================================
# --- PRETEST: the whole participant flow as a preview ---
# ==========================================================
PRETEST_TYPE_LABELS = {'organic': ('result', 'Organic result'), 'ai': ('result_ai', 'AI overview'),
                       'chatbot': ('result_chatbot', 'Chatbot answer'), 'serp': ('serp', 'Search result page (SERP)'),
                       'ai_source': ('result_ai_source', 'AI source'), 'image': ('result_image', 'Image result')}


def _survey_used(json_data):
    return bool(json_data and json_data.strip() not in ('', '[]'))


def pretest_steps(study):
    """
    The pages a participant of this study sees, in order: [(kind, label, payload)].
    Only what is switched on in the study design; for the assessment one example item per
    assessable result type (an item that can be assessed now, otherwise any item of that type).
    """
    steps = [('start', 'Start page', None)]           # with the welcome text, if there is one
    if study.consent_text:
        steps.append(('consent', 'Consent', None))
    if _survey_used(study.pre_survey_json):
        steps.append(('survey', 'Pre-survey', 'pre'))
    rules = assignment.StudyRules(study)
    for t in assignment.allowed_types(study):
        item_id = db.session.execute(rules.assessable(t).limit(1)).scalar()
        if item_id is None:
            item_id = db.session.query(t.model.id).filter(t.model.study_id == study.id).limit(1).scalar()
        if item_id is not None:
            task_type, label = PRETEST_TYPE_LABELS[t.key]
            steps.append(('assessment', f'Assessment: {label}', (t, item_id, task_type)))
    if _survey_used(study.post_survey_json):
        steps.append(('survey', 'Post-survey', 'post'))
    steps.append(('completed', 'End page', None))
    return steps


@app.route('/study/<study_id>/pretest', defaults={'step': 1})
@app.route('/study/<study_id>/pretest/<int:step>')
@login_required
@study_access_required(arg="study_id")
def pretest(study_id, step):
    """Walk through all pages of the study as a participant would see them. Nothing is saved."""
    study = Study.query.get_or_404(study_id)
    set_language(study)                         # participant frame and language, as participants see it
    steps = pretest_steps(study)
    step = max(1, min(step, len(steps)))
    kind, label, payload = steps[step - 1]
    nav = {
        'step': step, 'total': len(steps), 'label': label,
        'steps': [(i + 1, s[1]) for i, s in enumerate(steps)],
        'prev_url': url_for('pretest', study_id=study.id, step=step - 1) if step > 1 else None,
        'next_url': url_for('pretest', study_id=study.id, step=step + 1) if step < len(steps) else None,
        'exit_url': url_for('study', id=study.id),
        'missing': [PRETEST_TYPE_LABELS[t.key][1] for t in assignment.allowed_types(study)
                    if not any(s[0] == 'assessment' and s[2][0] is t for s in steps)],
    }
    if kind == 'consent':
        return render_template('surveys/consent.html', study=study, participant=None, declined=False,
                               form=FlaskForm(), is_preview=True, pretest=nav)
    if kind == 'start':
        from ..forms import JoinForm
        form = JoinForm()
        form.new.label.text, form.returning.label.text = tr('Start the study'), tr('I have taken part before')
        return render_template('participants/join.html', study=study, form=form, pretest=nav, is_preview=True)
    if kind == 'survey':
        json_data = study.pre_survey_json if payload == 'pre' else study.post_survey_json
        return render_template('surveys/survey.html', title=survey_title(payload),
                               questions=json.loads(json_data) if json_data else [], study=study,
                               is_preview=True, pretest=nav)
    if kind == 'assessment':
        t, item_id, task_type = payload
        task_item = db.session.get(t.model, item_id)
        answers = [Answer(question=q, question_id=q.id) for q in study.questions]
        n_types = sum(1 for s in steps if s[0] == 'assessment')
        n = sum(1 for s in steps[:step] if s[0] == 'assessment')
        return render_template('assessments/assessment.html', form=FlaskForm(), answers=answers, task_item=task_item,
                               task_type=task_type, preview_tasks=None, all=n_types, closed=n - 1,
                               pct=round(100 * (n - 1) / n_types), show_urls=study.show_urls, study=study,
                               errors={}, submitted_data={}, is_preview=True, pretest=nav)
    return render_template('assessments/assessments.html', study=study, participant=None, answers_all=1,
                           answers_closed=1, pct=100, is_preview=True, finished=True, pretest=nav)
