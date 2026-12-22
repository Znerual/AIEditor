import io
import os
import subprocess
import sys
import types

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url

from conftest import DATABASE_URL
from models import FileContent, SequenceEmbedding, db

SRC = os.path.join(os.path.dirname(__file__), "..", "src")


@pytest.fixture(autouse=True)
def no_textract(monkeypatch):
    monkeypatch.setitem(sys.modules, "textract", types.ModuleType("textract"))


def upload(client, user, name, body):
    response = client.post("/api/extract_text", headers=user.headers,
                           data={"files": (io.BytesIO(body), name)}, content_type="multipart/form-data")
    return response.get_json()["results"][0]


@pytest.fixture
def two(make_user):
    return make_user("a@example.org"), make_user("b@example.org")


def test_same_name_with_different_content(client, two):
    first = upload(client, two[0], "notes.txt", b"notes of the first user")
    second = upload(client, two[1], "notes.txt", b"notes of the second user")

    assert first["success"] and second["success"], second
    assert first["file_id"] != second["file_id"]


def test_same_content_gives_each_user_their_own_entry(client, two):
    first = upload(client, two[0], "a.txt", b"identical file content")
    second = upload(client, two[1], "b.txt", b"identical file content")

    assert second["success"], second
    assert first["file_id"] != second["file_id"]
    assert client.get(f"/api/content/{second['file_id']}", headers=two[1].headers).status_code == 200


def test_own_duplicate_is_reused(client, two):
    first = upload(client, two[0], "a.txt", b"identical file content")
    again = upload(client, two[0], "a.txt", b"identical file content")
    assert again["file_id"] == first["file_id"]


def test_files_without_extractable_text(client, two):
    assert upload(client, two[0], "a.txt", b"\x00\x01")["success"]
    assert upload(client, two[0], "b.txt", b"\x00\x02")["success"]


def test_same_user_cannot_overwrite_a_name(client, two):
    upload(client, two[0], "notes.txt", b"the first version of it")
    second = upload(client, two[0], "notes.txt", b"the second version of it")
    assert not second["success"]
    assert "already exists" in second["error"]


def test_embeddings_of_identical_text_stay_with_both_files(app, client, two, monkeypatch):
    from embedding_manager import EmbeddingManager
    monkeypatch.setattr(EmbeddingManager, "_get_single_embedding",
                        staticmethod(lambda pair, debug=True: ([0.1] * 768, pair[1])))
    first = upload(client, two[0], "a.txt", b"One sentence of shared text.")
    second = upload(client, two[1], "b.md", b"One sentence of shared text.\n")

    with app.app_context():
        for result in (first, second):
            EmbeddingManager.get_embeddings(db.session.get(FileContent, result["file_id"]))
            db.session.commit()
        for result in (first, second):
            entry = db.session.get(FileContent, result["file_id"])
            assert len(entry.file_embeddings.first().sequences) == 1
        assert SequenceEmbedding.query.count() == 2


# The unique constraints that create_all produced before this change
OLD_SCHEMA = [
    "ALTER TABLE file_contents DROP CONSTRAINT uq_file_contents_user_filepath",
    "ALTER TABLE file_contents DROP CONSTRAINT uq_file_contents_user_content_hash",
    "DROP INDEX ix_file_contents_filepath",
    "CREATE UNIQUE INDEX ix_file_contents_filepath ON file_contents (filepath)",
    "ALTER TABLE file_contents ADD CONSTRAINT file_contents_content_hash_key UNIQUE (content_hash)",
    "ALTER TABLE file_contents ADD CONSTRAINT file_contents_text_content_hash_key UNIQUE (text_content_hash)",
    "DROP INDEX ix_sequence_embeddings_sequence_hash",
    "ALTER TABLE sequence_embeddings ADD CONSTRAINT sequence_embeddings_sequence_hash_key UNIQUE (sequence_hash)",
]

UPGRADE = """
from flask import Flask
from flask_migrate import Migrate, upgrade
from config import Config
from models import db
app = Flask('app')
app.config.from_object(Config)
db.init_app(app)
Migrate(app, db)
with app.app_context():
    db.create_all()
    upgrade(directory='migrations')
"""


def unique_columns(engine):
    found = set()
    for table in ("file_contents", "sequence_embeddings"):
        inspector = inspect(engine)
        found |= {(table, *c["column_names"]) for c in inspector.get_unique_constraints(table)}
        found |= {(table, *i["column_names"]) for i in inspector.get_indexes(table) if i["unique"]}
    return found - {("file_contents", "id"), ("sequence_embeddings", "id")}


@pytest.mark.parametrize("old", [True, False], ids=["existing database", "fresh database"])
def test_migration(server, old):
    name = "eddy_migration_test"
    url = make_url(DATABASE_URL).set(database=name)
    admin = create_engine(DATABASE_URL, isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.execute(text(f"DROP DATABASE IF EXISTS {name}"))
        connection.execute(text(f"CREATE DATABASE {name}"))
    engine = create_engine(url)
    try:
        with engine.begin() as connection:
            connection.execute(text("CREATE EXTENSION vector"))
        db.metadata.create_all(engine)
        with engine.begin() as connection:
            for statement in OLD_SCHEMA if old else []:
                connection.execute(text(statement))
        engine.dispose()

        env = dict(os.environ, EDDY_DATABASE_URL=url.render_as_string(hide_password=False))
        result = subprocess.run([sys.executable, "-c", UPGRADE], cwd=SRC, env=env,
                                capture_output=True, text=True, timeout=120)

        assert result.returncode == 0, result.stderr
        assert unique_columns(engine) == {
            ("file_contents", "user_id", "filepath"), ("file_contents", "user_id", "content_hash")}
    finally:
        engine.dispose()
        with admin.connect() as connection:
            connection.execute(text(f"DROP DATABASE IF EXISTS {name}"))
        admin.dispose()
