"""Deleting users, documents and files with every dependent row present.

PostgreSQL enforces the foreign keys, as in production.
"""
import io

import pytest
from PIL import Image

from models import (DialogHistory, Document, DocumentEditAccess, DocumentReadAccess, FileContent, FileEmbedding,
                    SequenceEmbedding, Thumbnail, User, db)


def add_thumbnail(document_id):
    image = io.BytesIO()
    Image.new("RGB", (4, 4)).save(image, format="PNG")
    db.session.add(Thumbnail(image_data=image.getvalue(), document=db.session.get(Document, document_id)))
    db.session.commit()


def add_history(user, document_id):
    history = DialogHistory(user_id=user.id, document_id=document_id)
    history.turns = [{"user_message": "private"}]
    db.session.add(history)
    db.session.commit()


def add_embedding(**target):
    db.session.add(FileEmbedding(sequences=[SequenceEmbedding(sequence_hash="h", sequence_text="t",
                                                              embedding=[0.1] * 768)], **target))
    db.session.commit()


def add_file(user):
    entry = FileContent(user_id=user.id, filepath="a.txt", content=b"a", content_hash="a",
                        text_content="a", text_content_hash="a", size=1)
    db.session.add(entry)
    db.session.commit()
    return entry.id


def count(model, **criteria):
    return model.query.filter_by(**criteria).count()


@pytest.fixture
def admin(make_user):
    return make_user("admin@example.org", is_admin=True)


@pytest.fixture
def people(make_user):
    return [make_user(f"{name}@example.org") for name in ("alice", "bob", "carol")]


@pytest.fixture
def full_document(app, make_document, people):
    """A shared document with a thumbnail, chat histories and an embedding."""
    alice, bob, carol = people
    document_id = make_document(alice, editors=[bob], readers=[carol])
    with app.app_context():
        add_thumbnail(document_id)
        add_history(alice, document_id)
        add_history(bob, document_id)
        add_embedding(document_id=document_id)
    return document_id


def assert_document_gone(document_id):
    assert db.session.get(Document, document_id) is None
    for model in (DocumentReadAccess, DocumentEditAccess, DialogHistory, Thumbnail, FileEmbedding):
        assert count(model, document_id=document_id) == 0, model.__name__
    assert count(SequenceEmbedding) == 0


@pytest.mark.parametrize("url,as_admin", [("/api/user/document/", False), ("/api/admin/documents/", True)])
def test_delete_document_with_dependents(app, client, admin, people, full_document, url, as_admin):
    response = client.delete(url + full_document, headers=(admin if as_admin else people[0]).headers)

    assert response.status_code == 200
    with app.app_context():
        assert_document_gone(full_document)


def test_delete_file_content_removes_its_embeddings(app, client, admin, people):
    with app.app_context():
        file_id = add_file(people[0])
        add_embedding(content_id=file_id)

    assert client.delete(f"/api/admin/file_contents/{file_id}", headers=admin.headers).status_code == 200
    with app.app_context():
        assert count(FileContent) == count(FileEmbedding) == count(SequenceEmbedding) == 0


def delete_user(client, admin, user):
    return client.delete(f"/api/admin/users/{user.id}", headers=admin.headers)


def test_delete_user_with_everything(app, client, admin, people, make_document):
    alice, bob, _ = people
    own = make_document(alice)
    foreign = make_document(bob, editors=[alice])
    also_foreign = make_document(bob, readers=[alice])
    with app.app_context():
        add_thumbnail(own)
        add_history(alice, own)
        add_history(alice, foreign)
        add_history(bob, foreign)
        add_embedding(document_id=own)
        add_embedding(content_id=add_file(alice))

    assert delete_user(client, admin, alice).status_code == 200

    with app.app_context():
        assert db.session.get(User, alice.id) is None
        assert_document_gone(own)
        assert count(FileContent) == count(FileEmbedding) == 0
        assert count(DocumentEditAccess) == count(DocumentReadAccess) == 0
        assert [history.user_id for history in DialogHistory.query.all()] == [bob.id]
        assert db.session.get(Document, foreign) and db.session.get(Document, also_foreign)


def test_shared_document_passes_to_the_first_editor(app, client, admin, people, full_document):
    alice, bob, carol = people

    assert delete_user(client, admin, alice).status_code == 200

    with app.app_context():
        document = db.session.get(Document, full_document)
        assert document.user_id == bob.id
        assert count(DocumentEditAccess) == 0
        assert [entry.user_id for entry in DocumentReadAccess.query.all()] == [carol.id]
        assert [history.user_id for history in DialogHistory.query.all()] == [bob.id]
        assert count(Thumbnail) == count(FileEmbedding) == count(SequenceEmbedding) == 1


def test_document_shared_for_reading_passes_to_the_reader(app, client, admin, people, make_document):
    alice, bob, _ = people
    document_id = make_document(alice, readers=[bob])

    assert delete_user(client, admin, alice).status_code == 200

    with app.app_context():
        assert db.session.get(Document, document_id).user_id == bob.id
        assert count(DocumentReadAccess) == 0


def test_deleted_user_receives_nothing_more(client, admin, people, full_document, connect):
    alice, bob, _ = people
    owner, other = connect(alice), connect(bob)
    for session in (owner, other):
        session.emit("client_get_document", {"documentId": full_document})
    owner.get_received()

    delete_user(client, admin, alice)
    other.emit("client_title_change", {"documentId": full_document, "title": "after"})

    assert owner.get_received() == []
