"""Fetching user supplied URLs. A local server stands in for the web; nothing leaves the machine."""
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import safe_fetch
from models import FileContent

PAGE = b"<html><script>x()</script><body>Hello web</body></html>"


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/page":
            self.reply(200, PAGE)
        elif self.path == "/redirect":
            self.reply(302, b"", Location="/page")
        elif self.path == "/redirect-private":
            self.reply(302, b"", Location="http://internal.test/secret")
        elif self.path == "/redirect-file":
            self.reply(302, b"", Location="file:///etc/passwd")
        elif self.path == "/loop":
            self.reply(302, b"", Location="/loop")
        elif self.path == "/big":
            self.reply(200, b"a" * 4096)
        elif self.path == "/slow":
            self.send_response(200)
            self.end_headers()
            for _ in range(40):
                try:
                    self.wfile.write(b"a")
                    self.wfile.flush()
                except OSError:
                    return
                time.sleep(0.1)
        elif self.path == "/host":
            self.reply(200, self.headers["Host"].encode())
        else:
            self.reply(404, b"")

    def reply(self, status, body, **headers):
        self.send_response(status)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture
def web(monkeypatch):
    """http://public.test:<port> reaches the local server; internal.test is a private address."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    real_getaddrinfo = socket.getaddrinfo
    addresses = {"public.test": "127.0.0.1", "internal.test": "10.0.0.1"}

    def getaddrinfo(host, port, *args, **kwargs):
        return real_getaddrinfo(addresses.get(host, host), port, *args, **kwargs)

    real_is_public = safe_fetch.is_public_address
    monkeypatch.setattr(safe_fetch.socket, "getaddrinfo", getaddrinfo)
    monkeypatch.setattr(safe_fetch, "is_public_address",
                        lambda address: address == "127.0.0.1" or real_is_public(address))
    yield f"http://public.test:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


@pytest.mark.parametrize("address", [
    "127.0.0.1", "0.0.0.0", "10.1.2.3", "172.16.0.1", "192.168.1.1", "169.254.169.254", "100.64.0.1",
    "224.0.0.1", "::1", "::", "fe80::1", "fc00::1", "::ffff:127.0.0.1", "::ffff:10.0.0.1", "ff02::1"])
def test_non_public_addresses(address):
    assert not safe_fetch.is_public_address(address)


@pytest.mark.parametrize("address", ["93.184.215.14", "2606:2800:21f:cb07:6820:80da:af6b:8b2c"])
def test_public_addresses(address):
    assert safe_fetch.is_public_address(address)


@pytest.mark.parametrize("url", [
    "file:///etc/passwd", "ftp://example.org/x", "gopher://example.org", "//example.org", "example.org",
    "http://", "http://127.0.0.1:5000/health", "http://[::1]/", "http://169.254.169.254/latest/",
    "http://2130706433/", "http://localhost/", "http://user@127.0.0.1/", "http://a b/"])
def test_refused_urls(url):
    with pytest.raises(safe_fetch.FetchError):
        safe_fetch.fetch(url)


def test_fetches_a_page_and_keeps_the_host_header(web):
    result = safe_fetch.fetch(web + "/page")
    assert (result.status, result.content, result.content_type) == (200, PAGE, "text/html")
    assert safe_fetch.fetch(web + "/host").content.decode() == web[len("http://"):]


def test_follows_redirects(web):
    assert safe_fetch.fetch(web + "/redirect").content == PAGE


@pytest.mark.parametrize("path", ["/redirect-private", "/redirect-file", "/loop", "/missing"])
def test_refused_responses(web, path):
    with pytest.raises(safe_fetch.FetchError):
        safe_fetch.fetch(web + path)


def test_size_limit(web):
    with pytest.raises(safe_fetch.FetchError, match="large"):
        safe_fetch.fetch(web + "/big", max_bytes=1000)


def test_time_limit_covers_slow_bodies(web):
    started = time.monotonic()
    with pytest.raises(safe_fetch.FetchError, match="long"):
        safe_fetch.fetch(web + "/slow", deadline=1)
    assert time.monotonic() - started < 3


def test_fetch_website_route(web, client, make_user):
    user = make_user("a@example.org")
    response = client.get("/api/fetch-website", query_string={"url": web + "/page"}, headers=user.headers)
    assert response.status_code == 200
    assert response.data == PAGE
    assert response.headers["Content-Security-Policy"] == "sandbox"


@pytest.mark.parametrize("path", ["fetch", "extract"])
def test_routes_refuse_internal_addresses(client, make_user, path):
    user = make_user("a@example.org")
    url = "http://127.0.0.1:1/"
    if path == "fetch":
        response = client.get("/api/fetch-website", query_string={"url": url}, headers=user.headers)
    else:
        response = client.post("/api/extract_text_website", json={"url": url}, headers=user.headers)
    assert response.status_code == 400


def test_extract_text_website(app, web, client, make_user):
    user = make_user("a@example.org")
    response = client.post("/api/extract_text_website", json={"url": web + "/page"}, headers=user.headers)
    assert response.get_json()["text_extracted"] == "Hello web"
    with app.app_context():
        assert FileContent.query.one().user_id == user.id
