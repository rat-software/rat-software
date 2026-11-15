"""
Access control for participant pages.

Participants have no account: they join a study (and get a user name + 4-digit code), or come
back with name + code or with their resume link. Before, the participant id in the URL was all
it took to see and change someone's assessments (/participant/124, /assessment/124/7, ...).

Now joining, logging in and the resume link record the participant in the browser session
(signed cookie); every participant page checks it. Several participants can be remembered in
one browser (e.g. a shared lab computer). Wrong codes are counted: a user name is locked for
15 minutes after 10 wrong codes, and one IP address gets at most 50 wrong codes per 15 minutes.
"""
from datetime import datetime, timedelta
from functools import wraps
from ipaddress import ip_address

from flask import abort, flash, redirect, request, session, url_for

from .. import db
from ..models import Participant, ParticipantLoginFailure

SESSION_KEY = 'rat_participants'
MAX_REMEMBERED = 10
LOCK_WINDOW = timedelta(minutes=15)
MAX_FAILURES_PER_PARTICIPANT = 10
MAX_FAILURES_PER_IP = 50


def remember_participant(participant):
    """Allow this browser to open the participant's pages (after join, login or resume link)."""
    ids = [i for i in session.get(SESSION_KEY, []) if i != participant.id]
    session[SESSION_KEY] = (ids + [participant.id])[-MAX_REMEMBERED:]
    session.permanent = True


def is_remembered(participant_id):
    try:
        return int(participant_id) in session.get(SESSION_KEY, [])
    except (TypeError, ValueError):
        return False


def participant_required(arg='participant_id', study_arg='study_id'):
    """
    Decorator for participant pages: the participant (URL argument ``arg``) must be remembered
    in this browser, and a study in the URL (``study_arg``) must be one of theirs. Otherwise the
    visitor is sent to the login with user name and code.
    """
    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            participant = db.get_or_404(Participant, _int_or_404(kwargs.get(arg)))
            study_id = kwargs.get(study_arg)
            if not is_remembered(participant.id):
                flash('Please log in with your user name and code to continue.', 'warning')
                target = study_id or next((s.id for s in participant.studies), None)
                if target is None:
                    abort(403)
                return redirect(url_for('returning_participant', study_id=target))
            if study_id is not None and _int_or_404(study_id) not in {s.id for s in participant.studies}:
                abort(404)
            return view(*args, **kwargs)
        return wrapper
    return decorator


def _int_or_404(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        abort(404)


def client_ip():
    """
    The visitor's IP address. Behind the nginx reverse proxy (requests from localhost) the
    address nginx passes in X-Real-IP; a direct request cannot fake it.
    """
    remote = request.remote_addr or ''
    try:
        from_proxy = ip_address(remote).is_loopback
    except ValueError:
        from_proxy = False
    if from_proxy:
        forwarded = (request.headers.get('X-Real-IP') or '').strip()
        if forwarded:
            return forwarded[:64]
    return remote[:64]


def login_blocked(participant):
    """True if wrong codes for this participant or from this IP exceeded the limit recently."""
    since = datetime.utcnow() - LOCK_WINDOW
    recent = ParticipantLoginFailure.query.filter(ParticipantLoginFailure.created_at >= since)
    if participant is not None and \
            recent.filter(ParticipantLoginFailure.participant_id == participant.id).count() >= MAX_FAILURES_PER_PARTICIPANT:
        return True
    return recent.filter(ParticipantLoginFailure.ip == client_ip()).count() >= MAX_FAILURES_PER_IP


def record_login_failure(participant):
    db.session.add(ParticipantLoginFailure(participant_id=participant.id if participant else None,
                                           ip=client_ip(), created_at=datetime.utcnow()))
    ParticipantLoginFailure.query.filter(
        ParticipantLoginFailure.created_at < datetime.utcnow() - timedelta(days=1)).delete()
    db.session.commit()


def check_code(participant, code):
    """
    Compare a participant's code. Returns 'ok', 'wrong' or 'locked'.
    A locked name (or IP) is not checked at all, so guessing does not continue during the lock.
    """
    if login_blocked(participant):
        return 'locked'
    try:
        ok = participant is not None and participant.password is not None and int(participant.password) == int(code)
    except (TypeError, ValueError):
        ok = False
    if ok:
        return 'ok'
    record_login_failure(participant)
    return 'wrong'
