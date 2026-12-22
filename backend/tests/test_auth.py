import os
from datetime import datetime, timedelta, timezone

import jwt
import pytest

from models import User, db


def token(payload, secret=None):
    return jwt.encode(payload, secret or os.environ["EDDY_SECRET_KEY"], algorithm="HS256")


def bearer(value):
    return {"Authorization": f"Bearer {value}"}


def later(hours=1):
    return datetime.now(timezone.utc) + timedelta(hours=hours)


def test_valid_token(client, make_user):
    user = make_user("a@example.org")
    assert client.get("/api/authenticate_token", headers=user.headers).status_code == 200


def test_expired_token(client, make_user):
    user = make_user("a@example.org")
    expired = token({"user_id": str(user.id), "exp": later(-1)})
    assert client.get("/api/authenticate_token", headers=bearer(expired)).status_code == 401


def test_token_without_expiry(client, make_user):
    user = make_user("a@example.org")
    eternal = token({"user_id": str(user.id)})
    assert client.get("/api/authenticate_token", headers=bearer(eternal)).status_code == 401


def test_token_signed_with_another_key(client, make_user):
    user = make_user("a@example.org")
    forged = token({"user_id": str(user.id), "exp": later()}, secret="x" * 40)
    assert client.get("/api/authenticate_token", headers=bearer(forged)).status_code == 401


@pytest.mark.parametrize("header", ["Bearer", "nonsense", "Basic abc def"])
def test_malformed_header(client, header):
    for path in ("/api/authenticate_token", "/api/admin/users"):
        assert client.get(path, headers={"Authorization": header}).status_code == 401


def test_removed_admin_rights_apply_to_issued_tokens(app, client, make_user):
    admin = make_user("admin@example.org", is_admin=True)
    assert client.get("/api/admin/users", headers=admin.headers).status_code == 200
    with app.app_context():
        db.session.get(User, admin.id).is_admin = False
        db.session.commit()
    assert client.get("/api/admin/users", headers=admin.headers).status_code == 403


def test_token_of_deleted_user(app, client, make_user):
    user = make_user("a@example.org")
    with app.app_context():
        db.session.delete(db.session.get(User, user.id))
        db.session.commit()
    assert client.get("/api/user/content", headers=user.headers).status_code == 401


def test_server_refuses_to_start_without_secret(server, monkeypatch):
    from auth import Auth
    monkeypatch.setattr(Auth, "SECRET_KEY", None)
    with pytest.raises(RuntimeError, match="EDDY_SECRET_KEY"):
        server.create_app()
