"""
Changing SECURITY_PASSWORD_SALT without locking everybody out.

Flask-Security signs every password with SECURITY_PASSWORD_SALT (HMAC) before hashing it, so the
stored hashes only match with the salt they were created with. A new salt alone would make every
password wrong. During a change, put the old value(s) into SECURITY_PASSWORD_SALT_PREVIOUS
(comma-separated): a password that only matches with an old salt is accepted once and stored again
with the current salt. Remove SECURITY_PASSWORD_SALT_PREVIOUS once all users have logged in
(or have reset their password).

Installations that never set the salt used the built-in value 'fallback-salt' of older versions.
"""
import base64
import hashlib
import hmac

from flask import current_app


# The salt of installations that never set one (older versions). Always tried last, also without
# SECURITY_PASSWORD_SALT_PREVIOUS: forgetting that setting during the update (or restoring an old database copy)
# must not lock everybody out. The password itself still has to be right.
LEGACY_SALT = 'fallback-salt'


def previous_salts():
    value = current_app.config.get('SECURITY_PASSWORD_SALT_PREVIOUS') or ''
    current = current_app.config.get('SECURITY_PASSWORD_SALT')
    salts = [s.strip() for s in value.split(',') if s.strip() and s.strip() != current]
    if LEGACY_SALT != current and LEGACY_SALT not in salts:
        salts.append(LEGACY_SALT)
    return salts


def verify_with_previous_salt(user, password):
    """True if the password matches with an old salt; the hash is then renewed with the current salt."""
    if not user.password or not password:
        return False
    salts = previous_salts()
    if not salts:
        return False
    security = current_app.extensions['security']
    context = security.pwd_context
    for salt in salts:
        signed = base64.b64encode(hmac.new(salt.encode('utf-8'), password.encode('utf-8'), hashlib.sha512).digest())
        if context.identify(user.password) == 'bcrypt':
            signed = signed[:72]
        try:
            ok = context.verify(signed, user.password)
        except (ValueError, TypeError):
            ok = False
        if ok:
            from flask_security.utils import hash_password
            user.password = hash_password(password)
            security.datastore.put(user)       # the login view commits
            current_app.logger.info('Password of user %s moved to the current SECURITY_PASSWORD_SALT', user.id)
            return True
    return False
