import os
import subprocess
import sys

from models import User

SRC = os.path.join(os.path.dirname(__file__), "..", "src")


def test_register_ignores_client_admin_flag(app, client):
    response = client.post("/api/register", json={
        "email": "eve@example.org", "password": "password", "isAdmin": True, "is_admin": True})

    assert response.status_code == 201
    assert response.get_json()["user"]["isAdmin"] is False
    with app.app_context():
        assert User.query.filter_by(email="eve@example.org").one().is_admin is False
    headers = {"Authorization": f"Bearer {response.get_json()['token']}"}
    assert client.get("/api/admin/users", headers=headers).status_code == 403


def run_create_admin(*args, password=""):
    return subprocess.run([sys.executable, "create_admin.py", *args], cwd=SRC, input=password,
                          capture_output=True, text=True, timeout=60)


def test_create_admin_creates_and_promotes(app, make_user):
    result = run_create_admin("root@example.org", password="s3cret-password\n")
    assert result.returncode == 0, result.stderr
    make_user("bob@example.org")
    result = run_create_admin("bob@example.org")
    assert result.returncode == 0, result.stderr

    with app.app_context():
        root = User.query.filter_by(email="root@example.org").one()
        assert root.is_admin and root.check_password("s3cret-password")
        bob = User.query.filter_by(email="bob@example.org").one()
        assert bob.is_admin and bob.check_password("password")
