"""
Changing SECURITY_PASSWORD_SALT (app/utils/password_salt.py): passwords stored with an old salt
keep working while SECURITY_PASSWORD_SALT_PREVIOUS names that salt, and are stored again with
the current salt at the login.
"""
from datetime import datetime

import pytest
from flask_security import hash_password

from app import db
from app.models import User

EMAIL = 'old-salt-user@example.com'
PASSWORD = 'Old-Salt-Pass-1!'


@pytest.fixture
def old_salt_user(app):
    current = app.config['SECURITY_PASSWORD_SALT']
    with app.app_context():
        app.config['SECURITY_PASSWORD_SALT'] = 'fallback-salt'       # hash as an old installation did
        stored = hash_password(PASSWORD)
        app.config['SECURITY_PASSWORD_SALT'] = current
        user = User(email=EMAIL, password=stored, active=True, confirmed_at=datetime.now(),
                    fs_uniquifier='old-salt-user-uniquifier')
        db.session.add(user)
        db.session.commit()
        user_id = user.id
    yield user_id, stored
    app.config['SECURITY_PASSWORD_SALT_PREVIOUS'] = ''
    with app.app_context():
        db.session.delete(db.session.get(User, user_id))
        db.session.commit()


def _login(app, password=PASSWORD):
    client = app.test_client()
    r = client.post('/login', data={'email': EMAIL, 'password': password}, follow_redirects=False)
    return r.status_code == 302


def _stored(app, user_id):
    with app.app_context():
        return db.session.get(User, user_id).password


def test_the_legacy_salt_works_without_the_setting(app, old_salt_user):
    """'fallback-salt' (older versions) is always tried: a forgotten SECURITY_PASSWORD_SALT_PREVIOUS or a restored
    old database must not lock everybody out (local test 2026-11-25: fresh database copy, old hashes)."""
    user_id, stored = old_salt_user
    app.config['SECURITY_PASSWORD_SALT_PREVIOUS'] = ''
    assert _login(app)
    assert _stored(app, user_id) != stored                     # stored again with the current salt


def test_another_old_salt_still_needs_the_setting(app):
    current = app.config['SECURITY_PASSWORD_SALT']
    with app.app_context():
        app.config['SECURITY_PASSWORD_SALT'] = 'some-custom-old-salt'
        stored = hash_password(PASSWORD)
        app.config['SECURITY_PASSWORD_SALT'] = current
        user = User(email=EMAIL, password=stored, active=True, confirmed_at=datetime.now(),
                    fs_uniquifier='custom-salt-user-uniquifier')
        db.session.add(user)
        db.session.commit()
        user_id = user.id
    try:
        app.config['SECURITY_PASSWORD_SALT_PREVIOUS'] = ''
        assert not _login(app)
        app.config['SECURITY_PASSWORD_SALT_PREVIOUS'] = 'some-custom-old-salt'
        assert _login(app)
    finally:
        app.config['SECURITY_PASSWORD_SALT_PREVIOUS'] = ''
        with app.app_context():
            db.session.delete(db.session.get(User, user_id))
            db.session.commit()


def test_old_salt_is_accepted_once_and_the_password_is_renewed(app, old_salt_user):
    user_id, stored = old_salt_user
    app.config['SECURITY_PASSWORD_SALT_PREVIOUS'] = 'some-other, fallback-salt'
    assert _login(app)
    renewed = _stored(app, user_id)
    assert renewed != stored
    # the renewed hash works with the current salt alone
    app.config['SECURITY_PASSWORD_SALT_PREVIOUS'] = ''
    assert _login(app)


def test_wrong_password_stays_wrong(app, old_salt_user):
    user_id, stored = old_salt_user
    app.config['SECURITY_PASSWORD_SALT_PREVIOUS'] = 'fallback-salt'
    assert not _login(app, 'wrong-password')
    assert _stored(app, user_id) == stored
