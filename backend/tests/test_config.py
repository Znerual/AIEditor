import os
import subprocess
import sys

SRC = os.path.join(os.path.dirname(__file__), "..", "src")


def load_config(**environment):
    env = {key: value for key, value in os.environ.items() if not key.startswith("EDDY_")}
    env.update(environment)
    return subprocess.run(
        [sys.executable, "-c",
         "from config import Config; print(Config.SQLALCHEMY_DATABASE_URI); print(Config.CORS_ORIGINS)"],
        cwd=SRC, env=env, capture_output=True, text=True, timeout=60)


def test_database_url_comes_from_environment():
    result = load_config(EDDY_DATABASE_URL="postgresql://u:p@db.example/eddy")
    assert result.stdout.splitlines()[0] == "postgresql://u:p@db.example/eddy"


def test_no_database_password_is_built_in():
    assert load_config().stdout.splitlines()[0] == "None"


def test_default_origins_are_local_development_only():
    assert load_config().stdout.splitlines()[1] == "['http://localhost:3000', 'http://127.0.0.1:3000']"


def test_origins_are_configurable():
    result = load_config(EDDY_CORS_ORIGINS="https://a.example/, https://b.example")
    assert result.stdout.splitlines()[1] == "['https://a.example', 'https://b.example']"


def test_wildcard_origin_is_refused():
    result = load_config(EDDY_CORS_ORIGINS="*")
    assert result.returncode != 0
    assert "EDDY_CORS_ORIGINS" in result.stderr


def test_unknown_origin_gets_no_cors_headers(client):
    evil = client.get("/api/test", headers={"Origin": "https://evil.example"})
    assert "Access-Control-Allow-Origin" not in evil.headers
    good = client.get("/api/test", headers={"Origin": "http://localhost:3000"})
    assert good.headers["Access-Control-Allow-Origin"] == "http://localhost:3000"


def test_preflight_allows_the_methods_the_frontend_uses(client):
    response = client.options("/api/user/document/x", headers={
        "Origin": "http://localhost:3000", "Access-Control-Request-Method": "DELETE"})
    assert "DELETE" in response.headers.get("Access-Control-Allow-Methods", "")


def bound_host(**environment):
    """Runs app.py as the development server, without opening a socket."""
    env = {key: value for key, value in os.environ.items() if key != "EDDY_HOST"}
    env.pop("GEMINI_API_KEY", None)
    env.update(environment)
    script = ("import runpy, flask_socketio, llm_manager\n"
              "llm_manager.LLMManager.create_llm = lambda *args, **kwargs: None\n"  # no model, no network
              "flask_socketio.SocketIO.run = lambda self, app, **options: print('HOST', options['host'])\n"
              "runpy.run_path('app.py', run_name='__main__')\n")
    result = subprocess.run([sys.executable, "-c", script], cwd=SRC, env=env,
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr[-2000:]
    return [line for line in result.stdout.splitlines() if line.startswith("HOST")]


def test_development_server_listens_on_localhost_only(app):
    assert bound_host() == ["HOST 127.0.0.1"]


def test_development_server_address_is_configurable(app):
    assert bound_host(EDDY_HOST="0.0.0.0") == ["HOST 0.0.0.0"]


def test_a_missing_model_key_is_named():
    env = {key: value for key, value in os.environ.items() if key != "GEMINI_API_KEY"}
    script = "from llm_manager import LLMManager; LLMManager().create_llm('fast')"
    result = subprocess.run([sys.executable, "-c", script], cwd=SRC, env=env,
                            capture_output=True, text=True, timeout=60)
    assert "RuntimeError: Set GEMINI_API_KEY" in result.stderr
