"""
Access control for researcher-facing study routes.

A study may only be viewed or changed by the researchers linked to it
(``study.users``) or by a super admin. Every route that receives a study id,
or an object that belongs to a study (question, query, serp, participant),
must pass through these helpers.
"""
from functools import wraps

from flask import abort, flash, redirect, request, url_for
from flask_security import current_user

from .. import db
from ..models import Study, Qs_Study


def _int_or_404(value):
    """URL ids arrive as strings; anything non-numeric is simply not found."""
    try:
        return int(value)
    except (TypeError, ValueError):
        abort(404)


def is_super_admin(user=None):
    user = user if user is not None else current_user
    return bool(user and getattr(user, "is_authenticated", False) and getattr(user, "super_admin", False))


def _is_member(obj, user):
    return any(u.id == user.id for u in obj.users)


def can_access_study(study, user=None):
    """Return True if the user may view and edit the study."""
    user = user if user is not None else current_user
    if study is None or not user or not getattr(user, "is_authenticated", False):
        return False
    return is_super_admin(user) or _is_member(study, user)


def get_study_or_403(study_id):
    """Load a study or abort with 404 (unknown) / 403 (not allowed)."""
    study = db.get_or_404(Study, _int_or_404(study_id))
    if not can_access_study(study):
        abort(403)
    return study


def get_qs_study_or_403(qs_study_id):
    """Same check for query sampler studies."""
    qs_study = db.get_or_404(Qs_Study, _int_or_404(qs_study_id))
    if not (is_super_admin() or _is_member(qs_study, current_user)):
        abort(403)
    return qs_study


def study_access_required(arg="id", resolve=None):
    """
    Decorator for routes that carry a study reference in their URL.

    ``arg`` names the URL parameter. ``resolve`` optionally maps that value to
    a study id, for routes addressed by a child object (e.g. a question id).
    The decorator must sit below ``@login_required``.
    """
    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            value = kwargs.get(arg)
            study_id = resolve(value) if resolve else value
            study = get_study_or_403(study_id)
            # A study that is being deleted in the background can only be deleted
            # (resume) any more; every other page sends the user to the dashboard.
            if study.deletion_started_at is not None and view.__name__ != "delete_study":
                flash(f'The study "{study.name}" is being deleted.', "info")
                return redirect(url_for("dashboard"))
            return view(*args, **kwargs)
        return wrapper
    return decorator


# Participant pages that must not be used while a study is being deleted
PARTICIPANT_ENDPOINTS = {"new_participant", "returning_participant", "assessments", "assessment",
                         "dynamic_survey"}


def block_participants_of_deleted_study():
    """before_request hook: participant pages of a study under deletion answer 404."""
    if request.endpoint not in PARTICIPANT_ENDPOINTS:
        return None
    study_id = (request.view_args or {}).get("study_id")
    try:
        study = db.session.get(Study, int(study_id))
    except (TypeError, ValueError):
        return None
    if study is not None and study.deletion_started_at is not None:
        abort(404)
    return None


def qs_study_access_required(arg="id"):
    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            get_qs_study_or_403(kwargs.get(arg))
            return view(*args, **kwargs)
        return wrapper
    return decorator


# Resolvers for routes addressed by a child object -------------------------

def study_id_of_question(question_id):
    from ..models import Question
    return db.get_or_404(Question, _int_or_404(question_id)).study_id


def study_id_of_query(query_id):
    # Query has a column named "query", which shadows Model.query, so use db.get_or_404.
    from ..models import Query
    return db.get_or_404(Query, _int_or_404(query_id)).study_id


def study_id_of_serp(serp_id):
    from ..models import Serp
    return db.get_or_404(Serp, _int_or_404(serp_id)).study_id
