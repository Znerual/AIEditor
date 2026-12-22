import pytest

from models import DialogHistory, Document, db


def events(socket_client, name=None):
    received = socket_client.get_received()
    return [event for event in received if name is None or event["name"] == name]


def names(socket_client):
    return [event["name"] for event in socket_client.get_received()]


def stored(app, document_id):
    with app.app_context():
        document = db.session.get(Document, document_id)
        return document.title, document.get_current_delta().ops


@pytest.fixture
def two_users(make_user, make_document):
    alice, mallory = make_user("alice@example.org"), make_user("mallory@example.org")
    return alice, mallory, make_document(alice, "secret text\n"), make_document(mallory)


def open_document(socket_client, document_id):
    socket_client.emit("client_get_document", {"documentId": document_id})
    socket_client.get_received()


def test_document_is_only_sent_to_the_requester(connect, two_users):
    alice, mallory, secret_document, _ = two_users
    bystander, anonymous = connect(mallory), connect(None)
    owner = connect(alice)

    owner.emit("client_get_document", {"documentId": secret_document})

    assert "server_sent_document_content" in names(owner)
    assert names(bystander) == []
    assert names(anonymous) == []


def test_authentication_failure_is_only_sent_to_the_requester(connect, two_users):
    alice = two_users[0]
    owner, anonymous = connect(alice), connect(None)

    anonymous.emit("client_get_document", {"documentId": two_users[2]})

    assert "server_authentication_failed" in names(anonymous)
    assert names(owner) == []


@pytest.mark.parametrize("event,extra", [
    ("client_text_change", {"delta": [{"insert": "defaced "}]}),
    ("client_title_change", {"title": "defaced"}),
])
def test_cannot_change_foreign_document_after_opening_own(app, connect, two_users, event, extra):
    _, mallory, secret_document, own_document = two_users
    before = stored(app, secret_document)
    attacker = connect(mallory)
    open_document(attacker, own_document)

    attacker.emit(event, {"documentId": secret_document, **extra})

    assert stored(app, secret_document) == before


def test_owner_can_still_change_text(app, connect, two_users):
    alice, _, document_id, _ = two_users
    owner = connect(alice)
    open_document(owner, document_id)

    owner.emit("client_text_change", {"documentId": document_id, "delta": [{"insert": "new "}]})

    assert stored(app, document_id)[1][0]["insert"].startswith("new ")


def test_no_suggestions_for_foreign_document(server, connect, two_users, monkeypatch):
    _, mallory, secret_document, own_document = two_users
    seen = []
    monkeypatch.setattr(server.socket_manager._autocomplete_manager, "get_suggestions",
                        lambda **kwargs: seen.append(kwargs["content"]) or ["x"])
    attacker = connect(mallory)
    open_document(attacker, own_document)

    attacker.emit("client_request_suggestions", {"documentId": secret_document, "requestId": 1})

    assert seen == []


def test_structure_cannot_be_taken_from_foreign_document(server, connect, two_users, monkeypatch):
    _, mallory, secret_document, own_document = two_users
    seen = []
    monkeypatch.setattr(server.socket_manager._structure_manager, "extract_structure",
                        lambda text: seen.append(text) or "# x")
    monkeypatch.setattr(server.socket_manager._structure_manager, "apply_structure",
                        lambda document, structure: structure)
    attacker = connect(mallory)
    open_document(attacker, own_document)

    attacker.emit("client_structure_uploaded", {"content_type": "document", "file_id": secret_document})

    assert seen == []


def test_leave_cannot_be_announced_in_foreign_document(connect, two_users):
    alice, mallory, secret_document, _ = two_users
    owner = connect(alice)
    open_document(owner, secret_document)

    connect(mallory).emit("client_leave_document", {"documentId": secret_document})

    assert names(owner) == []


def test_revoked_access_applies_to_open_session(app, client, connect, two_users, make_user):
    alice, _, document_id, _ = two_users
    editor = make_user("editor@example.org")
    url = f"/api/documents/{document_id}/collaborators"
    client.post(url, headers=alice.headers, json={"email": editor.email, "rights": "edit"})
    session = connect(editor)
    open_document(session, document_id)
    client.post(url, headers=alice.headers, json={"email": editor.email, "rights": "read"})
    before = stored(app, document_id)

    session.emit("client_text_change", {"documentId": document_id, "delta": [{"insert": "late "}]})
    session.emit("client_structure_accepted", {"documentId": document_id, "content": [{"insert": "x\n"}]})

    assert stored(app, document_id) == before


def test_chat_needs_access_to_the_open_document(server, app, client, connect, two_users, make_user, monkeypatch):
    alice, _, document_id, _ = two_users
    reader = make_user("reader@example.org")
    url = f"/api/documents/{document_id}/collaborators"
    client.post(url, headers=alice.headers, json={"email": reader.email})
    session = connect(reader)
    open_document(session, document_id)
    from models import DocumentReadAccess
    with app.app_context():
        DocumentReadAccess.query.filter_by(user_id=reader.id).delete()
        db.session.commit()
    seen = []
    monkeypatch.setattr(server.socket_manager._dialog_manager, "get_response_stream",
                        lambda *args: seen.append(args) or iter(()))

    session.emit("client_chat", {"text": "what does it say?"})

    assert seen == []


def test_delete_chat_history_only_removes_own(app, connect, two_users):
    alice, mallory, secret_document, _ = two_users
    with app.app_context():
        history = DialogHistory(user_id=alice.id, document_id=secret_document)
        history.turns = [{"user_message": "private"}]
        db.session.add(history)
        db.session.commit()

    connect(mallory).emit("client_delete_chat_history", {"document_id": secret_document})

    with app.app_context():
        assert DialogHistory.query.filter_by(user_id=alice.id).one().turns


def add_file(app, owner, name, text_content):
    from models import FileContent
    with app.app_context():
        entry = FileContent(user_id=owner.id, filepath=name, content=text_content.encode(),
                            content_hash=name, text_content=text_content, text_content_hash=name, size=1)
        db.session.add(entry)
        db.session.commit()
        return entry.id


def test_foreign_content_cannot_be_used_as_context(server, app, connect, two_users, monkeypatch):
    alice, mallory, secret_document, own_document = two_users
    foreign_file = add_file(app, alice, "secret.txt", "alice only")
    own_file = add_file(app, mallory, "mine.txt", "mallory")
    manager = server.socket_manager
    stored_selections, chat_selections = [], []
    monkeypatch.setattr(manager._autocomplete_manager, "on_user_content_change",
                        lambda user_id, selection: stored_selections.append(selection))
    monkeypatch.setattr(manager._dialog_manager, "get_response_stream",
                        lambda user_id, text, document_id, selection: chat_selections.append(selection) or iter(()))
    attacker = connect(mallory)
    open_document(attacker, own_document)
    own = {"file_id": own_file, "content_type": "file_content"}

    attacker.emit("client_content_changes", [
        {"file_id": foreign_file, "content_type": "file_content"},
        {"file_id": secret_document, "content_type": "document"},
        own,
    ])
    attacker.emit("client_chat", {"text": "summarise"})

    assert stored_selections == [[own]]
    assert chat_selections == [[own]]


def test_content_selection_is_not_shared_between_users(server, app, connect, two_users, monkeypatch):
    alice, mallory, alice_document, mallory_document = two_users
    alice_file = add_file(app, alice, "alice.txt", "alice only")
    mallory_file = add_file(app, mallory, "mallory.txt", "mallory only")
    manager = server.socket_manager
    chats = []
    monkeypatch.setattr(manager._autocomplete_manager, "on_user_content_change", lambda *args: None)
    monkeypatch.setattr(manager._dialog_manager, "get_response_stream",
                        lambda user_id, text, document_id, selection: chats.append(selection) or iter(()))
    first, second = connect(alice), connect(mallory)
    open_document(first, alice_document)
    open_document(second, mallory_document)
    alice_selection = [{"file_id": alice_file, "content_type": "file_content"}]
    mallory_selection = [{"file_id": mallory_file, "content_type": "file_content"}]

    first.emit("client_content_changes", alice_selection)
    second.emit("client_content_changes", mallory_selection)
    first.emit("client_chat", {"text": "hi"})
    second.emit("client_chat", {"text": "hi"})

    assert chats == [alice_selection, mallory_selection]


def test_autocomplete_cache_is_not_reused_across_documents(server):
    autocomplete = server.socket_manager._autocomplete_manager
    autocomplete.last_search_cache.clear()
    autocomplete.get_suggestions(user_id="1", content="abc", cursor_position=1)
    autocomplete.get_suggestions(user_id="2", content="abc", cursor_position=1)
    assert set(autocomplete.last_search_cache) == {"1", "2"}
