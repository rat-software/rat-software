"""
Reset the password of an existing RAT user from the command line.

    cd rat-frontend
    python reset_rat_password.py

The script asks for the e-mail address and the new password (hidden input).
Nothing is stored in this file or printed. Existing logins of the user are
ended (the session identifier is renewed), so the new password applies
immediately everywhere.

It works on the database schema of any RAT version (also before 'flask db upgrade'):
it reads and writes only the columns every version has, and sets
force_password_change only where that column exists.
"""
import re
import sys
import uuid
from getpass import getpass

from dotenv import load_dotenv

load_dotenv()

MIN_LENGTH = 8


def _masked_db_uri(uri):
    """Show the database URI without user name and password."""
    return re.sub(r"//[^@/]*@", "//***@", uri or "")


def user_exists(engine, email):
    from sqlalchemy import text
    with engine.connect() as conn:
        return conn.execute(text('SELECT 1 FROM "user" WHERE lower(email) = :e'), {"e": email.lower()}).first() is not None


def reset_password(engine, email, password_hash, force=False):
    """
    Store a new password hash for the user with this e-mail (any case) with plain SQL, so it works on the
    schema of any RAT version. Returns (email as stored, active, force applied), or None if there is no such user.
    """
    from sqlalchemy import inspect, text
    columns = {c["name"] for c in inspect(engine).get_columns("user")}
    with engine.begin() as conn:
        row = conn.execute(text('SELECT id, email, active FROM "user" WHERE lower(email) = :e'),
                           {"e": email.lower()}).first()
        if row is None:
            return None
        values = {"id": row.id, "password": password_hash, "uniq": uuid.uuid4().hex}   # new uniquifier: ends logins
        sets = ["password = :password", "fs_uniquifier = :uniq"]
        applied_force = False
        if "force_password_change" in columns:
            sets.append("force_password_change = :force")
            values["force"] = bool(force)
            applied_force = bool(force)
        conn.execute(text(f'UPDATE "user" SET {", ".join(sets)} WHERE id = :id'), values)
    return row.email, row.active, applied_force


def main():
    try:
        from app import app, db
        from flask_security.utils import hash_password
    except ImportError as e:
        print(f"Error: could not import the RAT app ({e}). Run this from rat-frontend/ with the venv active.")
        sys.exit(1)

    print("====================================================")
    print("          RAT SOFTWARE - RESET USER PASSWORD        ")
    print("====================================================")

    with app.app_context():
        print(f"Database: {_masked_db_uri(app.config.get('SQLALCHEMY_DATABASE_URI'))}")

        email = input("E-mail of the user: ").strip()
        if not email or not user_exists(db.engine, email):
            print(f"Error: no user with the e-mail '{email}'.")
            sys.exit(1)

        password = getpass(f"New password (min. {MIN_LENGTH} characters, input hidden): ")
        if len(password) < MIN_LENGTH:
            print(f"Error: the password must have at least {MIN_LENGTH} characters.")
            sys.exit(1)
        if getpass("Repeat the new password: ") != password:
            print("Error: the passwords do not match.")
            sys.exit(1)

        force = input("Must the user choose a new password after logging in? (y/n): ").strip().lower()

        result = reset_password(db.engine, email, hash_password(password), force in ("y", "yes", "j", "ja"))
        if result is None:
            print(f"Error: no user with the e-mail '{email}'.")
            sys.exit(1)
        stored_email, active, forced = result
        if active is False:
            print("Note: this account is deactivated (active = false); the user still cannot log in.")

        print("----------------------------------------------------")
        print(f"SUCCESS: password of '{stored_email}' was reset.")
        if forced:
            print("The user is asked to choose a new password after the next login.")
        print("----------------------------------------------------")


if __name__ == "__main__":
    main()
