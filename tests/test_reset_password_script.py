"""
rat-frontend/reset_rat_password.py works on the schema of any RAT version (local test 2026-11-25: the development
database still had the schema of main, and loading the hardening user model failed with "column show_guidance
does not exist"). It reads and writes only columns every version has.
"""
import importlib.util
import os

from sqlalchemy import create_engine, text

SCRIPT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'rat-frontend', 'reset_rat_password.py')
spec = importlib.util.spec_from_file_location('reset_rat_password_script', SCRIPT)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def _engine(new_schema):
    engine = create_engine('sqlite://')
    extra = ', force_password_change BOOLEAN, show_guidance BOOLEAN' if new_schema else ''
    with engine.begin() as conn:
        conn.execute(text(f'CREATE TABLE "user" (id INTEGER PRIMARY KEY, email TEXT, password TEXT, active BOOLEAN, '
                          f'fs_uniquifier TEXT{extra})'))
        conn.execute(text('INSERT INTO "user" (id, email, password, active, fs_uniquifier) '
                          "VALUES (2, 'Someone@Example.org', 'old-hash', 1, 'old-uniq')"))
    return engine


def _row(engine):
    with engine.connect() as conn:
        return conn.execute(text('SELECT * FROM "user" WHERE id = 2')).mappings().first()


def test_old_schema_without_the_new_columns():
    engine = _engine(new_schema=False)
    assert mod.user_exists(engine, 'someone@example.org')
    result = mod.reset_password(engine, 'someone@example.org', 'new-hash', force=True)
    assert result == ('Someone@Example.org', 1, False)          # force cannot be stored there
    row = _row(engine)
    assert row['password'] == 'new-hash'
    assert row['fs_uniquifier'] != 'old-uniq'                   # existing logins end


def test_new_schema_stores_the_force_flag():
    engine = _engine(new_schema=True)
    stored_email, active, forced = mod.reset_password(engine, 'SOMEONE@example.org', 'new-hash', force=True)
    assert forced is True and _row(engine)['force_password_change'] in (1, True)
    assert _row(engine)['password'] == 'new-hash'


def test_unknown_address():
    engine = _engine(new_schema=False)
    assert not mod.user_exists(engine, 'nobody@example.org')
    assert mod.reset_password(engine, 'nobody@example.org', 'x') is None
    assert _row(engine)['password'] == 'old-hash'


def test_script_no_longer_loads_the_user_model():
    src = open(SCRIPT, encoding='utf-8').read()
    assert 'from app.models import User' not in src
