from models import DialogHistory


def open_document(connect, user, document_id):
    socket_client = connect(user)
    socket_client.emit("client_get_document", {"documentId": document_id})
    return {event["name"]: event["args"][0] for event in socket_client.get_received()}


def test_document_without_chat(app, connect, make_user, make_document):
    user = make_user("a@example.org")
    document_id = make_document(user)

    received = open_document(connect, user, document_id)

    assert "error" not in received
    assert received["server_sent_chat_history"] == {
        "documentId": document_id, "messages": [], "unresolved_edits": []}


def test_unknown_document(app, connect, make_user):
    user = make_user("a@example.org")
    received = open_document(connect, user, "does-not-exist")
    assert "server_sent_document_content" not in received
    with app.app_context():
        assert DialogHistory.query.count() == 0
