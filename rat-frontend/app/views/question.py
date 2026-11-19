"""
Question configuration routing module for the RAT application.

Manages backend interfaces for creating research questionnaire tasks, displaying 
paginated question views, updating dependent choice lists, and structuring full study schema 
transfers using automated JSON serialization wrappers.
"""

from .. import app, db
from ..utils.access import study_access_required, study_id_of_question
from ..forms import QuestionForm, ConfirmationForm, ImportQuestionsForm
from ..models import Study, Option, QuestionType, Question, Answer
from ..helpers import get_options
from flask import Blueprint, render_template, flash, redirect, url_for, request, Response
from flask_security import login_required
import json
from datetime import datetime

@app.route("/study/<id>/questions", methods=['GET', 'POST'])
@login_required
@study_access_required()
def questions(id):
    """
    Displays a paginated list of evaluation questions created for a specific study.

    Args:
        id (str or int): The unique identifier matching the target Study record.

    Returns:
        str: Rendered HTML workspace page displaying the study questions list.
    """
    study = Study.query.get_or_404(id)
    page = request.args.get('page', 1, type=int)
    pagination = db.session.query(Question).filter(Question.study_id == study.id).order_by(Question.position).paginate(page=page, per_page=10)

    return render_template("questions/questions.html",
                           study=study,
                           pagination=pagination)


@app.route("/question/<id>", methods=["GET", "POST"])
@login_required
@study_access_required(resolve=study_id_of_question)
def question(id):
    """
    Displays option choice criteria and configuration properties for a single question.

    Args:
        id (str or int): The unique database identifier matching the target Question record.

    Returns:
        str: Rendered detailed details screen template context framework.
    """
    question = Question.query.get_or_404(id)
    form = get_options(question)

    return render_template("questions/question.html",
                           question=question,
                           form=form)


@app.route("/study/<id>/question/new", methods=["GET", "POST"])
@login_required
@study_access_required()
def new_question(id):
    """
    Coordinates form evaluations to insert a brand new survey question item into a study loop.

    Parses option lists dynamically depending on structural presentation choices 
    (Likert matrices, standard checkbox controls, numeric ranges) and assigns sequential order indicators.

    Args:
        id (str or int): The unique identifier matching the targeted Study profile.

    Returns:
        Response: Relational view redirections or the question design sheet workspace.
    """
    study = Study.query.get(id)
    q_count = db.session.query(Question).filter(Question.study == study).count()
    q_pos = q_count + 1
    form = QuestionForm()
    form.q_type.choices = [(q.display, q.name) for q in QuestionType.query.all()]

    if form.is_submitted():
        # Initialize position counter for options
        i = 1
        options = []

        # Process options based on the selected question type
        if form.q_type.data == "scale_number":
            for k, v in form.ranges.data[0].items():
                if k != "csrf_token":
                    o = Option()
                    o.value = str(v)
                    o.label = str(k)
                    o.position = i
                    options.append(o)
                    i += 1

        if form.q_type.data in ["true_false", "likert_scale", "multiple_choice"]:
            for data in form.options.data:
                if not (data.get("label") or "").strip() and not (data.get("value") or "").strip():
                    continue                                   # empty row
                o = Option()
                o.value = data["value"]
                o.label = data["label"]
                o.position = i
                options.append(o)
                i += 1

        problems = []
        if not (form.text.data or '').strip():
            problems.append('Please enter the question.')
        if form.q_type.data in ["true_false", "likert_scale", "multiple_choice"]:
            if len(options) < 2:
                problems.append('Please give at least two answer options.')
            if any(not (o.label or '').strip() or not (o.value or '').strip() for o in options):
                problems.append('Every answer option needs a label and a value.')
        if problems:
            for text in problems:
                flash(text, 'danger')
            return render_template("questions/new_question.html", form=form, q_pos=form.position.data or q_pos)

        # Get the question type from the database
        type = QuestionType.query.filter_by(display=form.q_type.data).first()

        # Create a new question and associate it with the study and options
        q = Question()
        q.title = form.text.data
        q.questiontype = type
        q.position = form.position.data
        q.study = Study.query.get(id)
        q.options.extend(options)

        # Add the new question and options to the database
        insert = options
        insert.append(q)
        db.session.add_all(insert)
        db.session.commit()

        flash("Your question has been created.", "success")
        return redirect(url_for("questions", id=id))

    return render_template("questions/new_question.html", form=form, q_pos=q_pos)


@app.route("/question/<id>/delete", methods=["GET", "POST"])
@login_required
@study_access_required(resolve=study_id_of_question)
def delete_question(id):
    """
    Deletes an evaluation question along with all matching submission rows and option lists.

    Args:
        id (str or int): The unique database identifier tracking the target Question record.

    Returns:
        str: Rendered validation warning workspace or targeted view redirections.
    """
    question = Question.query.get_or_404(id)
    form = ConfirmationForm()

    if form.is_submitted():
        if form.submit.data:
            study_id = question.study.id

            # answers and options in bulk (one by one took minutes for large studies)
            Answer.query.filter_by(question_id=question.id).delete(synchronize_session=False)
            Option.query.filter_by(question_id=question.id).delete(synchronize_session=False)
            db.session.delete(question)

            db.session.commit()

            flash('Question deleted', 'success')
            return redirect(url_for('questions', id=study_id))

    from sqlalchemy import func
    answers, participants = db.session.query(func.count(Answer.id), func.count(func.distinct(Answer.participant_id)))         .filter(Answer.question_id == question.id, Answer.status == 1).one()
    return render_template('questions/delete_question.html',
                           form=form,
                           question=question, answers_count=answers, participants_count=participants)

@app.route("/study/<id>/questions/export")
@login_required
@study_access_required()
def export_questions_json(id):
    """
    Exports the complete structure list of questions and related options into a JSON document.

    Args:
        id (str or int): The unique database identifier tracking the target Study profile.

    Returns:
        Response: A Flask download stream passing the serialized JSON text attachment.
    """
    study = Study.query.get_or_404(id)
    questions = Question.query.filter_by(study_id=study.id).order_by(Question.position).all()
    
    export_data = []
    
    for q in questions:
        q_data = {
            'title': q.title,
            'type_display': q.questiontype.display, 
            'position': q.position,
            'options': [],
            'ranges': [] 
        }
        
        # Serialize Options
        for opt in q.options:
            q_data['options'].append({
                'label': opt.label,
                'value': opt.value,
                'position': opt.position
            })
            
        export_data.append(q_data)
    
    # Create JSON string
    json_str = json.dumps(export_data, indent=4)
    
    # Create response as file download
    filename = f"questions_export_study_{study.id}_{datetime.now().strftime('%Y%m%d')}.json"
    
    return Response(
        json_str,
        mimetype='application/json',
        headers={'Content-Disposition': f'attachment;filename={filename}'}
    )


@app.route("/study/<id>/questions/import", methods=["GET", "POST"])
@login_required
@study_access_required()
def import_questions_json(id):
    """
    Parses an uploaded JSON document to batch insert questions into a research study.

    Evaluates schemas for missing database category lookups and ignores structural conflicts 
    if a matching text item exists inside the destination tables.

    Args:
        id (str or int): The unique database identifier tracking the target destination Study.

    Returns:
        str: Rendered target file capture blueprint or forward route instructions.
    """
    study = Study.query.get_or_404(id)
    form = ImportQuestionsForm()
    
    if form.validate_on_submit():
        f = form.file.data
        try:
            data = json.load(f)
            
            if not isinstance(data, list):
                raise ValueError("JSON must be a list of questions")
            
            imported_count = 0
            skipped_count = 0
            
            # Get current question count to append new ones at the end
            current_count = db.session.query(Question).filter(Question.study_id == study.id).count()
            position_offset = current_count + 1
            
            for index, item in enumerate(data):
                title = item.get('title')
                type_display = item.get('type_display')
                
                # 1. Find Question Type
                q_type = QuestionType.query.filter_by(display=type_display).first()
                if not q_type:
                    flash(f"Unknown question type '{type_display}' for question '{title}'. Skipped.", "warning")
                    skipped_count += 1
                    continue
                
                # 2. Check for Duplicates in THIS study
                exists = Question.query.filter_by(
                    study_id=study.id, 
                    title=title, 
                    questiontype_id=q_type.id
                ).first()
                
                if exists:
                    skipped_count += 1
                    continue
                
                # 3. Create Question
                new_q = Question()
                new_q.title = title
                new_q.questiontype = q_type
                new_q.study_id = study.id
                new_q.position = position_offset + index 
                
                # 4. Create Options
                new_options = []
                if 'options' in item:
                    for opt_data in item['options']:
                        o = Option()
                        o.label = opt_data.get('label')
                        o.value = opt_data.get('value')
                        o.position = opt_data.get('position')
                        new_options.append(o)
                
                new_q.options.extend(new_options)
                
                # Add to session
                db.session.add(new_q)
                for o in new_options:
                    db.session.add(o)
                
                imported_count += 1
            
            db.session.commit()
            
            if imported_count > 0:
                flash(f"Successfully imported {imported_count} questions.", "success")
            if skipped_count > 0:
                flash(f"Skipped {skipped_count} duplicates or invalid entries.", "warning")
                
            return redirect(url_for('questions', id=study.id))
            
        except Exception as e:
            db.session.rollback()
            app.logger.warning('Question import failed for study %s: %s', study.id, e)
            flash("The questions could not be imported. Please upload a JSON file exported from RAT "
                  "(study page: Questions, Export).", "danger")
            
    return render_template("questions/import_questions.html", study=study, form=form)

# Edit a question. Without given answers everything can change (text, position, answer options, slider range).
# Once participants have answered, only the wording, the position and the labels of the answers can change:
# the stored values must keep their meaning (agreement, export). Another type: create a new question.
SLIDER_KEYS = ('start', 'stop', 'step', 'start_text', 'stop_text')
SLIDER_TEXT_KEYS = ('start_text', 'stop_text')


@app.route("/question/<id>/edit", methods=["GET", "POST"])
@login_required
@study_access_required(resolve=study_id_of_question)
def edit_question(id):
    question = Question.query.get_or_404(id)
    display = question.questiontype.display if question.questiontype else ''
    given = Answer.query.filter_by(question_id=question.id, status=1).count()
    options = sorted(question.options, key=lambda o: o.position or 0)
    form = ConfirmationForm()                       # CSRF only

    if request.method == 'POST' and form.validate_on_submit():
        problems = []
        title = (request.form.get('title') or '').strip()
        if not title:
            problems.append('Please enter the question.')
        try:
            position = int(request.form.get('position') or question.position or 1)
        except ValueError:
            position = question.position or 1

        if display in ('true_false', 'likert_scale', 'multiple_choice'):
            if given:
                # labels only, matched by option id
                for o in options:
                    label = (request.form.get(f'label-{o.id}') or '').strip()
                    if not label:
                        problems.append('Every answer option needs a label.')
                        break
                    o.label = label
            else:
                rows = []
                i = 0
                while f'new-value-{i}' in request.form or f'new-label-{i}' in request.form:
                    v = (request.form.get(f'new-value-{i}') or '').strip()
                    l = (request.form.get(f'new-label-{i}') or '').strip()
                    if v or l:
                        rows.append((v, l))
                    i += 1
                if len(rows) < 2:
                    problems.append('Please give at least two answer options.')
                if any(not v or not l for v, l in rows):
                    problems.append('Every answer option needs a label and a value.')
                if not problems:
                    for o in options:
                        db.session.delete(o)
                    for pos, (v, l) in enumerate(rows, 1):
                        db.session.add(Option(question_id=question.id, value=v, label=l, position=pos))
        elif display == 'scale_number':
            by_label = {o.label: o for o in options}
            for key in (SLIDER_TEXT_KEYS if given else SLIDER_KEYS):
                value = (request.form.get(f'slider-{key}') or '').strip()
                if key not in SLIDER_TEXT_KEYS:
                    try:
                        float(value)
                    except ValueError:
                        problems.append('Start, end and step of the slider must be numbers.')
                        break
                if key in by_label:
                    by_label[key].value = value
                elif value:
                    db.session.add(Option(question_id=question.id, label=key, value=value, position=len(by_label) + 1))

        if problems:
            db.session.rollback()
            for p in problems:
                flash(p, 'danger')
        else:
            question.title, question.position = title, position
            db.session.commit()
            flash('The question has been saved.' + (
                ' Participants have already answered it: note the change of wording in your methods section.'
                if given else ''), 'success')
            return redirect(url_for('questions', id=question.study_id))

    slider = {o.label: o.value for o in options} if display == 'scale_number' else {}
    return render_template('questions/edit_question.html', question=question, display=display, given=given,
                           options=options, slider=slider, form=form,
                           slider_keys=SLIDER_KEYS, slider_text_keys=SLIDER_TEXT_KEYS)
