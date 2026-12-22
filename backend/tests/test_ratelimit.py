"""Rate limits. They are switched off for all other tests, see conftest.py."""
import os
import subprocess
import sys

import pytest

import ratelimit
from config import Config

SRC = os.path.join(os.path.dirname(__file__), "..", "src")


@pytest.fixture
def limits(monkeypatch):
    monkeypatch.setattr(Config, "RATE_LIMIT_ENABLED", True)
    monkeypatch.setattr(Config, "RATE_LIMITS", {scope: "2/minute" for scope in Config.RATE_LIMITS})
    ratelimit.reset()
    yield
    ratelimit.reset()


def names(socket_client):
    return [event["name"] for event in socket_client.get_received()]


def login(client, **kwargs):
    return client.post("/api/login", json={"email": "nobody@example.org", "password": "wrong"}, **kwargs)


def test_login_is_limited_per_address(client, limits):
    assert [login(client).status_code for _ in range(2)] == [401, 401]

    refused = login(client)

    assert refused.status_code == 429
    assert 0 < int(refused.headers["Retry-After"]) <= 60
    assert login(client, environ_base={"REMOTE_ADDR": "10.0.0.2"}).status_code == 401


def test_forwarded_header_is_not_trusted(client, limits):
    codes = [login(client, headers={"X-Forwarded-For": f"10.0.0.{number}"}).status_code for number in range(3)]

    assert codes == [401, 401, 429]


def test_registration_is_limited(client, limits):
    codes = [client.post("/api/register", json={"email": f"{number}@example.org", "password": "password"}).status_code
             for number in range(3)]

    assert codes == [201, 201, 429]


def test_search_is_limited_per_user(client, make_user, limits):
    alice, bob = make_user("alice@example.org"), make_user("bob@example.org")
    search = lambda user: client.get("/api/user/search_documents?search_term=x", headers=user.headers).status_code

    assert [search(alice) for _ in range(3)] == [200, 200, 429]
    assert search(bob) == 200


@pytest.fixture
def session(connect, make_user, make_document):
    alice = make_user("alice@example.org")
    document_id = make_document(alice)
    socket_client = connect(alice)
    socket_client.emit("client_get_document", {"documentId": document_id})
    socket_client.get_received()
    return alice, socket_client, document_id


def count_calls(monkeypatch, target, name, result):
    calls = []
    monkeypatch.setattr(target, name, lambda *args, **kwargs: calls.append(args) or result())
    return calls


def test_chat_and_structure_share_a_limit(server, session, limits, monkeypatch):
    _, socket_client, document_id = session
    manager = server.socket_manager
    chats = count_calls(monkeypatch, manager._dialog_manager, "get_response_stream", lambda: iter(()))
    structures = count_calls(monkeypatch, manager._structure_manager, "extract_structure", lambda: "# x")
    monkeypatch.setattr(manager._structure_manager, "apply_structure", lambda document, structure: structure)
    upload = {"content_type": "file_content", "text_extracted": "text"}

    socket_client.emit("client_chat", {"text": "one"})
    socket_client.emit("client_structure_uploaded", upload)
    socket_client.get_received()
    socket_client.emit("client_chat", {"text": "two"})
    socket_client.emit("client_structure_uploaded", upload)

    assert (len(chats), len(structures)) == (1, 1)
    assert names(socket_client) == ["server_error", "server_error"]


def test_suggestions_are_limited(server, session, limits, monkeypatch):
    _, socket_client, document_id = session
    calls = count_calls(monkeypatch, server.socket_manager._autocomplete_manager, "get_suggestions", lambda: [])

    for number in range(1, 4):
        socket_client.emit("client_request_suggestions", {"documentId": document_id, "requestId": number})

    assert len(calls) == 2


def test_limited_selection_embeds_nothing_new(server, app, session, limits, monkeypatch):
    from models import FileContent, db
    alice, socket_client, document_id = session
    with app.app_context():
        files = [FileContent(user_id=alice.id, filepath=name, content=b"x", content_hash=name, size=1)
                 for name in "abc"]
        db.session.add_all(files)
        db.session.commit()
        items = [{"file_id": entry.id, "content_type": "file_content"} for entry in files]
    autocomplete = server.socket_manager._autocomplete_manager
    monkeypatch.setattr(autocomplete, "user_content_file_selection", {})
    monkeypatch.setattr(autocomplete, "_handle_removed_content", lambda *args: None)
    embedded = count_calls(monkeypatch, autocomplete, "_handle_added_content", lambda: None)

    for selection in (items[:1], items[:2], items):
        socket_client.emit("client_content_changes", selection)

    assert len(embedded) == 2
    assert server.socket_manager.content_selections[(str(alice.id), document_id)] == items
    socket_client.emit("client_content_changes", items[1:])
    assert [item["file_id"] for item in autocomplete.user_content_file_selection[str(alice.id)]] == [items[1]["file_id"]]


def test_limits_are_configurable_and_can_be_switched_off():
    env = {key: value for key, value in os.environ.items() if not key.startswith("EDDY_")}
    env.update(EDDY_RATE_LIMIT_LOGIN="3/hour", EDDY_RATE_LIMIT_ENABLED="false", EDDY_TRUSTED_PROXIES="1")
    result = subprocess.run(
        [sys.executable, "-c", "from config import Config; print(Config.RATE_LIMIT_ENABLED, "
                               "Config.RATE_LIMITS['login'], Config.TRUSTED_PROXIES)"],
        cwd=SRC, env=env, capture_output=True, text=True, timeout=60)
    assert result.stdout.split() == ["False", "3/hour", "1"]


def test_forwarded_address_is_used_behind_a_configured_proxy(server, limits, monkeypatch):
    monkeypatch.setattr(Config, "TRUSTED_PROXIES", 1)
    client = server.create_app().test_client()

    codes = [login(client, headers={"X-Forwarded-For": "10.0.0.1"}).status_code for _ in range(3)]

    assert codes == [401, 401, 429]
    assert login(client, headers={"X-Forwarded-For": "10.0.0.2"}).status_code == 401
