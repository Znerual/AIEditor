"""Create an administrator, or promote an existing account.

Registration over the API never grants admin rights. Run this on the server,
with EDDY_DATABASE_URL set:

    python create_admin.py admin@example.org

A new account asks for a password (or reads one line from standard input).
The password of an existing account is not changed.
"""
import argparse
import getpass
import sys

from flask import Flask

from config import Config
from models import User, db


def read_password() -> str:
    if sys.stdin.isatty():
        password = getpass.getpass("Password for the new admin: ")
        if password != getpass.getpass("Repeat password: "):
            sys.exit("Passwords do not match")
        return password
    return sys.stdin.readline().rstrip("\n")


def main():
    parser = argparse.ArgumentParser(description="Create or promote an Eddy administrator")
    parser.add_argument("email")
    email = parser.parse_args().email

    if not Config.SQLALCHEMY_DATABASE_URI:
        sys.exit("EDDY_DATABASE_URL is not set")

    app = Flask(__name__)
    app.config.from_object(Config)
    db.init_app(app)

    with app.app_context():
        db.create_all()
        user = User.query.filter_by(email=email).first()
        if user:
            user.is_admin = True
            message = f"{email} is now an admin"
        else:
            password = read_password()
            if not password:
                sys.exit("A password is required")
            user = User(email=email, is_admin=True)
            user.set_password(password)
            db.session.add(user)
            message = f"Created admin {email}"
        db.session.commit()
        print(message)


if __name__ == "__main__":
    main()
