"""A user who loses access to a document must not receive anything about it any more.

There is no REST route that removes a collaborator, so the tests remove the access row
directly; deleting users and documents is covered through the admin routes.
"""
import pytest

from dialog_types import FinalResult
from models import DocumentEditAccess, DocumentReadAccess, db


def names(socket_client):
    return [event["name"] for event in socket_client.get_received()]


def open_document(socket_client, document_id):
    socket_client.emit("client_get_document", {"documentId": document_id})
    socket_client.get_received()


def revoke(app, user, document_id):
    with app.app_context():
        for model in (DocumentReadAccess, DocumentEditAccess):
            model.query.filter_by(user_id=user.id, document_id=document_id).delete()
        db.session.commit()


@pytest.fixture
def shared(connect, make_user, make_document):
    """A document opened by its owner, an editor and a reader."""
    alice, editor, reader = (make_user(f"{name}@example.org") for name in ("alice", "editor", "reader"))
    document_id = make_document(alice, editors=[editor], readers=[reader])
    sessions = [connect(alice), connect(editor), connect(reader)]
    for session in sessions:
        open_document(session, document_id)
    for session in sessions:
        session.get_received()
    return (alice, editor, reader), sessions, document_id


@pytest.mark.parametrize("event,extra,broadcast", [
    ("client_text_change", {"delta": [{"insert": "secret "}]}, "server_text_change"),
    ("client_title_change", {"title": "secret title"}, "server_title_change"),
    ("client_structure_accepted", {"content": [{"insert": "secret\n"}]}, "server_sent_accepted_new_structure"),
])
def test_revoked_user_receives_no_updates(app, shared, event, extra, broadcast):
    (_, editor, _), (owner, revoked, remaining), document_id = shared
    revoke(app, editor, document_id)

    owner.emit(event, {"documentId": document_id, **extra})

    assert names(revoked) == []
    assert broadcast in names(remaining)


def test_revoked_user_receives_no_content_selection(app, shared):
    (_, _, reader), (owner, remaining, revoked), _ = shared
    revoke(app, reader, shared[2])

    owner.emit("client_content_changes", [])

    assert names(revoked) == []
    assert "server_content_changes" in names(remaining)


def test_all_sessions_of_a_revoked_user_are_removed_from_the_room(server, app, connect, shared):
    (_, editor, _), (owner, first, _), document_id = shared
    second = connect(editor)
    open_document(second, document_id)
    second.get_received()
    first.get_received()
    owner.get_received()
    revoke(app, editor, document_id)

    owner.emit("client_title_change", {"documentId": document_id, "title": "new"})

    assert names(first) == [] and names(second) == []
    members = list(server.socketio.server.manager.get_participants("/", document_id))
    assert len(members) == 2


def test_revoked_user_cannot_send_edits(app, shared):
    (_, editor, _), (owner, revoked, _), document_id = shared
    revoke(app, editor, document_id)

    revoked.emit("client_text_change", {"documentId": document_id, "delta": [{"insert": "late "}]})

    assert names(owner) == []
    assert "server_text_change" not in names(revoked)


def test_chat_answer_stops_when_access_is_revoked(server, app, shared, monkeypatch):
    (_, _, reader), (_, _, session), document_id = shared

    def answer(*args):
        revoke(app, reader, document_id)
        yield FinalResult(status="completed", response="the secret", suggested_edits=[])

    monkeypatch.setattr(server.socket_manager._dialog_manager, "get_response_stream", answer)

    session.emit("client_chat", {"text": "what does it say?"})

    assert "server_chat_answer_final" not in names(session)


def test_revoked_user_cannot_delete_chat_history_of_the_document(app, shared):
    from models import DialogHistory
    (_, _, reader), (_, _, session), document_id = shared
    with app.app_context():
        history = DialogHistory(user_id=reader.id, document_id=document_id)
        history.turns = [{"user_message": "kept"}]
        db.session.add(history)
        db.session.commit()
    revoke(app, reader, document_id)

    session.emit("client_delete_chat_history", {"document_id": document_id})

    assert "server_deleted_chat_history" not in names(session)
