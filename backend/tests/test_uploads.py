import io
import os
import shutil

import pytest

from config import Config
from models import FileContent


@pytest.fixture
def user(make_user):
    return make_user("a@example.org")


@pytest.fixture
def tmp_root(server, tmp_path, monkeypatch):
    root = tmp_path / "uploads"
    root.mkdir()
    monkeypatch.setattr(Config, "TMP_PATH", str(root))
    return root


def upload_structure(client, user, name, body):
    return client.post("/api/upload_structure", headers=user.headers,
                       data={"file": (io.BytesIO(body), name)}, content_type="multipart/form-data")


needs_pandoc = pytest.mark.skipif(not shutil.which("pandoc"), reason="pandoc is not installed")


@needs_pandoc
def test_structure_upload_converts_to_markdown(client, user, tmp_root):
    response = upload_structure(client, user, "paper.html", b"<h1>Intro</h1><p>Text</p>")
    assert response.status_code == 200, response.get_json()
    assert "Intro" in response.get_json()["markdown"]
    assert os.listdir(tmp_root) == []


@needs_pandoc
def test_structure_upload_cannot_include_server_files(client, user, tmp_root, tmp_path):
    secret = tmp_path / "secret.tex"
    secret.write_text("TOPSECRET\n")
    body = f"\\section{{A}}\n\\input{{{secret}}}\n".encode()

    response = upload_structure(client, user, "paper.tex", body)

    assert "TOPSECRET" not in response.get_data(as_text=True)


@needs_pandoc
def test_failed_conversion_leaves_nothing_behind(client, user, tmp_root):
    response = upload_structure(client, user, "broken.docx", b"not a zip")
    assert response.status_code == 500
    assert str(tmp_root) not in response.get_data(as_text=True)
    assert os.listdir(tmp_root) == []


@needs_pandoc
@pytest.mark.parametrize("name", ["../../escape.md", "--output=x.md", "..", "äöü"])
def test_hostile_file_names(client, user, tmp_root, tmp_path, name):
    response = upload_structure(client, user, name, b"# A\n")
    assert response.status_code == 200, response.get_json()
    assert os.listdir(tmp_root) == []
    assert sorted(os.listdir(tmp_path)) == ["uploads"]


def test_text_extraction_keeps_safe_names(app, client, user, tmp_root, monkeypatch):
    import sys
    import types
    monkeypatch.setitem(sys.modules, "textract", types.ModuleType("textract"))
    for name, body in (("../../first.txt", b"first file content"), ("..", b"second file content")):
        response = client.post("/api/extract_text", headers=user.headers,
                               data={"files": (io.BytesIO(body), name)}, content_type="multipart/form-data")
        assert response.get_json()["results"][0]["success"], response.get_json()
    assert os.listdir(tmp_root) == []
    with app.app_context():
        assert sorted(entry.filepath for entry in FileContent.query.all()) == ["first.txt", "upload"]


def test_each_extraction_uses_its_own_directory(tmp_path, monkeypatch):
    """Two users uploading the same file name at the same time must not share a temporary file."""
    import sys
    import types
    from fileProcessor import FileProcessor
    monkeypatch.setitem(sys.modules, "textract", types.ModuleType("textract"))
    seen = []
    monkeypatch.setattr(FileProcessor, "read_text_file",
                        lambda self, path, encoding="utf-8": seen.append(path) or "some longer text content")
    processor = FileProcessor(str(tmp_path))

    processor.process_file_content("x.txt", b"one")
    processor.process_file_content("x.txt", b"two")

    assert os.path.dirname(seen[0]) != os.path.dirname(seen[1])
    assert os.listdir(tmp_path) == []
