"""
Reset the password of an existing RAT user from the command line.

    cd rat-frontend
    python reset_rat_password.py

The script asks for the e-mail address and the new password (hidden input).
Nothing is stored in this file or printed. Existing logins of the user are
ended (the session identifier is renewed), so the new password applies
immediately everywhere.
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


def main():
    try:
        from app import app, db
        from app.models import User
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
        user = User.query.filter(db.func.lower(User.email) == email.lower()).first() if email else None
        if user is None:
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

        user.password = hash_password(password)
        user.fs_uniquifier = uuid.uuid4().hex  # ends all existing logins of this user
        user.force_password_change = force in ("y", "yes", "j", "ja")
        if getattr(user, "active", True) is False:
            print("Note: this account is deactivated (active = false); the user still cannot log in.")
        db.session.commit()

        print("----------------------------------------------------")
        print(f"SUCCESS: password of '{user.email}' was reset.")
        if user.force_password_change:
            print("The user is asked to choose a new password after the next login.")
        print("----------------------------------------------------")


if __name__ == "__main__":
    main()
