"""Document, chat and file contents must not end up in the console or in eddy.log."""
import ast
import logging
import pathlib

from models import DialogHistory, db

SRC = pathlib.Path(__file__).parent.parent / "src"
MARKER = "XYZZYPRIVATE"


def test_no_print_in_the_server():
    offenders = []
    for path in SRC.glob("*.py"):
        if path.name == "create_admin.py":
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "print":
                offenders.append(f"{path.name}:{node.lineno}")
    assert offenders == []


def test_contents_are_not_logged(app, connect, make_user, make_document, caplog, capsys):
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.DEBUG, logger="eddy_logger")
    user = make_user("a@example.org")
    document_id = make_document(user, f"{MARKER} document\n")
    with app.app_context():
        history = DialogHistory(user_id=user.id, document_id=document_id)
        history.turns = [{"user_message": f"{MARKER} question", "function_calls": [], "decision": "apply"}]
        db.session.add(history)
        db.session.commit()
    socket_client = connect(user)

    socket_client.emit("client_get_document", {"documentId": document_id})
    socket_client.emit("client_request_suggestions", {"documentId": document_id, "requestId": 1})
    socket_client.emit("client_text_change", {"documentId": document_id, "delta": [{"insert": MARKER}]})
    socket_client.emit("client_content_changes", [
        {"file_id": document_id, "content_type": "unknown", "text_extracted": MARKER}])
    socket_client.emit("client_chat", {"text": f"{MARKER} chat"})

    output = capsys.readouterr()
    assert MARKER not in output.out + output.err + caplog.text
