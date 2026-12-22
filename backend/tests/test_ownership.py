import base64
import io

import pytest
from PIL import Image

from models import Thumbnail


def png():
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), "red").save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode()


@pytest.fixture
def people(make_user, make_document):
    owner, stranger = make_user("owner@example.org"), make_user("stranger@example.org")
    reader, editor = make_user("reader@example.org"), make_user("editor@example.org")
    document_id = make_document(owner, readers=[reader], editors=[editor])
    return owner, stranger, reader, editor, document_id


def create_thumbnail(client, user, document_id):
    return client.post("/api/thumbnails", headers=user.headers,
                       json={"document_id": document_id, "image_data": png()})


def thumbnail_count(app):
    with app.app_context():
        return Thumbnail.query.count()


@pytest.mark.parametrize("who,status", [("owner", 201), ("editor", 201), ("reader", 403), ("stranger", 403)])
def test_create_thumbnail_needs_write_access(app, client, people, who, status):
    owner, stranger, reader, editor, document_id = people
    user = {"owner": owner, "stranger": stranger, "reader": reader, "editor": editor}[who]

    assert create_thumbnail(client, user, document_id).status_code == status
    assert thumbnail_count(app) == (1 if status == 201 else 0)


def test_owner_can_delete_thumbnail(app, client, people):
    owner, document_id = people[0], people[4]
    thumbnail_id = create_thumbnail(client, owner, document_id).get_json()["thumbnail_id"]

    assert client.delete(f"/api/thumbnails/{thumbnail_id}", headers=owner.headers).status_code == 200
    assert thumbnail_count(app) == 0


@pytest.mark.parametrize("method", ["get", "delete"])
def test_stranger_cannot_use_thumbnail(app, client, people, method):
    owner, stranger, document_id = people[0], people[1], people[4]
    thumbnail_id = create_thumbnail(client, owner, document_id).get_json()["thumbnail_id"]

    response = getattr(client, method)(f"/api/thumbnails/{thumbnail_id}", headers=stranger.headers)

    assert response.status_code == 403
    assert thumbnail_count(app) == 1


def test_stranger_learns_nothing_about_collaborators(client, people):
    owner, stranger, document_id = people[0], people[1], people[4]

    response = client.get(f"/api/documents/{document_id}/collaborators", headers=stranger.headers)

    assert response.status_code == 403
    assert owner.email not in response.get_data(as_text=True)


@pytest.mark.parametrize("index", [2, 3])
def test_collaborator_sees_the_owner(client, people, index):
    response = client.get(f"/api/documents/{people[4]}/collaborators", headers=people[index].headers)
    assert response.get_json()["owner"]["email"] == people[0].email


def test_only_the_owner_adds_collaborators_or_deletes(client, people):
    stranger, editor, document_id = people[1], people[3], people[4]
    for user in (stranger, editor):
        added = client.post(f"/api/documents/{document_id}/collaborators", headers=user.headers,
                            json={"email": stranger.email, "rights": "edit"})
        assert added.status_code == 403
        assert client.delete(f"/api/user/document/{document_id}", headers=user.headers).status_code == 404


def test_every_api_route_requires_a_login(app, client):
    public = {"/api/login", "/api/register", "/health", "/api/test"}
    for rule in app.url_map.iter_rules():
        if rule.rule in public or rule.endpoint == "static":
            continue
        path = rule.rule
        for argument in rule.arguments:
            path = path.replace(f"<int:{argument}>", "1").replace(f"<string:{argument}>", "x").replace(f"<{argument}>", "x")
        method = sorted(rule.methods - {"HEAD", "OPTIONS"})[0]
        assert client.open(path, method=method).status_code == 401, f"{method} {path}"
