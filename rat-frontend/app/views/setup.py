"""
Getting started: the setup assistant for new studies, the example study and the getting-started help of an
account (assistant, page tour, tips). See app/utils/study_setup.py.
"""
import json
from datetime import datetime

from flask import current_app, flash, jsonify, redirect, render_template, request, url_for
from flask_security import current_user, login_required

from .. import app, db
from ..models import Study, User
from ..utils import study_setup


def _back(default):
    """The page the researcher came from (same site only)."""
    target = request.form.get('next') or ''
    if target.startswith('/') and not target.startswith('//') and '\\' not in target:
        return target
    return default


def _answers():
    try:
        answers = json.loads(request.form.get('answers') or request.get_data(as_text=True) or '{}')
    except ValueError:
        answers = {}
    return {str(k): str(v) for k, v in answers.items()} if isinstance(answers, dict) else {}


@app.route('/study/new/assistant/preview', methods=['POST'])
@login_required
def study_assistant_preview():
    done, next_step = study_setup.preview(_answers())
    return jsonify({'done': done, 'next': next_step})


@app.route('/study/new/assistant', methods=['POST'])
@login_required
def study_assistant_create():
    answers = _answers()
    name = (answers.get('name') or '').strip()[:255] or 'New study'
    study = Study(name=name, description='', status=0, created_at=datetime.now(), result_count=None)
    study.users.append(current_user)
    db.session.add(study)
    db.session.flush()
    done, next_step = study_setup.apply_answers(study, answers)
    user = db.session.get(User, current_user.id)
    user.prefers_blank_setup = False
    db.session.commit()
    # the details were shown in the chat; here only what to do next
    flash(f'Your study is set up ({len(done)} settings, as summarised in the assistant). You can change all of it '
          f'below. {next_step}', 'success')
    return redirect(url_for('study', id=study.id))


@app.route('/account/guidance', methods=['POST'])
@login_required
def toggle_guidance():
    user = db.session.get(User, current_user.id)
    user.show_guidance = not user.show_guidance
    if user.show_guidance:
        user.tour_done = False                  # switched on again: show the tour once more
    db.session.commit()
    flash('Getting-started help is ' + ('on: assistant for new studies, page tour and tips.' if user.show_guidance
                                         else 'off. You can switch it on again in the account menu.'), 'info')
    return redirect(_back(url_for('dashboard')))


@app.route('/account/tour', methods=['POST'])
@login_required
def tour_done():
    user = db.session.get(User, current_user.id)
    user.tour_done = True
    db.session.commit()
    return jsonify({'ok': True})


@app.route('/account/example-study', methods=['POST'])
@login_required
def add_example_study():
    user = db.session.get(User, current_user.id)
    try:
        study = study_setup.create_example_study(user)
    except Exception:
        db.session.rollback()
        current_app.logger.exception('The example study could not be created')
        flash('The example study could not be created. Please try again later.', 'danger')
        return redirect(url_for('dashboard'))
    flash('The example study is ready. Try the pretest, take part yourself, and delete it when you no longer '
          'need it.', 'success')
    return redirect(url_for('study', id=study.id))


def example_study_for_new_account(user):
    """A new account gets the example study once, on its first visit of the dashboard (not again after deleting
    it). Accounts that existed before were marked as done by migration 0019."""
    if user.example_study_created or not current_app.config.get('RAT_EXAMPLE_STUDY', True):
        return
    try:
        study_setup.create_example_study(user)
    except Exception:
        db.session.rollback()
        current_app.logger.exception('The example study for a new account could not be created')
        user = db.session.get(User, user.id)
        user.example_study_created = True       # do not try on every visit
        db.session.commit()


def assistant_page():
    from ..utils.services import query_sampler_available
    steps = study_setup.STEPS if query_sampler_available() else study_setup.steps_without_sampler()
    return render_template('studies/assistant.html', steps=steps, title='Set up a new study')
