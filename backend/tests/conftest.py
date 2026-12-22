"""Test setup: real PostgreSQL with pgvector, fake language models, no network.

Set EDDY_TEST_DATABASE_URL to use an existing, disposable database. Without it a
throwaway pgvector container is started on a random localhost port and removed
after the run. All tables of the test database are dropped.
"""
import atexit
import os
import secrets
import subprocess
import time
import uuid

import pytest
from sqlalchemy import create_engine, text

IMAGE = os.getenv("EDDY_TEST_PG_IMAGE", "pgvector/pgvector:pg16")


def _wait_for_database(url):
    deadline = time.time() + 60
    while True:
        try:
            engine = create_engine(url)
            with engine.begin() as connection:
                connection.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
            engine.dispose()
            return
        except Exception:
            if time.time() > deadline:
                raise
            time.sleep(0.5)


def _start_container():
    name = f"eddy-test-{uuid.uuid4().hex[:8]}"
    password = secrets.token_hex(12)
    subprocess.run(
        ["docker", "run", "-d", "--rm", "--name", name, "-p", "127.0.0.1::5432",
         "-e", f"POSTGRES_PASSWORD={password}", IMAGE],
        check=True, capture_output=True, timeout=120)
    port = subprocess.run(
        ["docker", "port", name, "5432/tcp"],
        check=True, capture_output=True, text=True, timeout=30,
    ).stdout.strip().rsplit(":", 1)[1]
    return name, f"postgresql://postgres:{password}@127.0.0.1:{port}/postgres"


def _remove_container():
    if _container:
        subprocess.run(["docker", "rm", "-f", _container], capture_output=True, timeout=60)


_container = None
DATABASE_URL = os.getenv("EDDY_TEST_DATABASE_URL")
if not DATABASE_URL:
    _container, DATABASE_URL = _start_container()
    atexit.register(_remove_container)
_wait_for_database(DATABASE_URL)

os.environ["EDDY_DATABASE_URL"] = DATABASE_URL
os.environ["EDDY_SECRET_KEY"] = secrets.token_hex(32)
os.environ.pop("GEMINI_API_KEY", None)
os.environ.pop("EDDY_CORS_ORIGINS", None)
os.environ["EDDY_RATE_LIMIT_ENABLED"] = "false"  # test_ratelimit.py switches them on


class FakeLLM:
    def generate_content(self, prompt, *args, **kwargs):
        return "fake answer"


@pytest.fixture(scope="session")
def server():
    from llm_manager import LLMManager
    LLMManager.create_llm = lambda self, *args, **kwargs: FakeLLM()

    from config import Config
    Config.SQLALCHEMY_DATABASE_URI = DATABASE_URL
    import app as server_module
    return server_module


@pytest.fixture
def app(server):
    from models import db
    with server.app.app_context():
        db.session.remove()
        db.drop_all()
        db.create_all()
    for attribute in ("content_selections",):
        getattr(server.socket_manager, attribute, {}).clear()
    server.socket_manager.active_users.clear()
    yield server.app
    with server.app.app_context():
        db.session.remove()


@pytest.fixture
def client(app):
    return app.test_client()


class Account:
    def __init__(self, user_id, email, token):
        self.id = user_id
        self.email = email
        self.token = token
        self.headers = {"Authorization": f"Bearer {token}"}


@pytest.fixture
def make_user(app):
    from auth import Auth
    from models import User, db

    def make(email, is_admin=False):
        with app.app_context():
            user = User(email=email, is_admin=is_admin)
            user.set_password("password")
            db.session.add(user)
            db.session.commit()
            return Account(user.id, email, Auth.generate_token(str(user.id), is_admin))

    return make


@pytest.fixture
def make_document(app):
    from models import Document, DocumentEditAccess, DocumentReadAccess, db

    def make(owner, text_content="hello\n", readers=(), editors=()):
        document_id = str(uuid.uuid4())
        with app.app_context():
            db.session.add(Document(id=document_id, user_id=owner.id, title="Title",
                                    content={"ops": [{"insert": text_content}]}))
            db.session.flush()
            for user in readers:
                db.session.add(DocumentReadAccess(document_id=document_id, user_id=user.id))
            for user in editors:
                db.session.add(DocumentEditAccess(document_id=document_id, user_id=user.id))
            db.session.commit()
        return document_id

    return make


@pytest.fixture
def connect(server, app):
    clients = []

    def make(account):
        query = f"token={account.token}" if account else ""
        socket_client = server.socketio.test_client(app, query_string=query)
        socket_client.get_received()
        clients.append(socket_client)
        return socket_client

    yield make
    for socket_client in clients:
        if socket_client.is_connected():
            socket_client.disconnect()
