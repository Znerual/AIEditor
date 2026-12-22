"""Fetches URLs given by users without giving them access to internal services.

Only http and https to public addresses are allowed. The address that was
checked is the one connected to, so a second DNS answer cannot redirect the
request. Every redirect is checked again. Size and total time are limited.
Proxy environment variables are not used.
"""
import ipaddress
import socket
import time
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import certifi
import urllib3

MAX_BYTES = 5 * 1024 * 1024
DEADLINE_SECONDS = 20
MAX_REDIRECTS = 5


class FetchError(Exception):
    """The URL is not allowed or could not be fetched. The message is safe to show."""


@dataclass
class FetchResult:
    status: int
    content: bytes
    content_type: str


def is_public_address(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    if ip.version == 6:
        embedded = ip.ipv4_mapped or ip.sixtofour
        if embedded:
            ip = embedded
    return ip.is_global and not ip.is_multicast


def _resolve(host: str, port: int) -> str:
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        raise FetchError("Host could not be resolved")
    addresses = [info[4][0] for info in infos]
    if not addresses or not all(is_public_address(address) for address in addresses):
        raise FetchError("Only public addresses can be fetched")
    return addresses[0]


def _open(url: str, timeout: float):
    try:
        parts = urlsplit(url)
        host, port = parts.hostname, parts.port
    except ValueError:
        raise FetchError("Invalid URL")
    if parts.scheme not in ("http", "https") or not host:
        raise FetchError("Only http and https URLs can be fetched")
    if parts.username or parts.password or any(c.isspace() or c == "\\" for c in url):
        raise FetchError("Invalid URL")

    default_port = 443 if parts.scheme == "https" else 80
    address = _resolve(host, port or default_port)

    host_header = f"[{host}]" if ":" in host else host
    if port and port != default_port:
        host_header = f"{host_header}:{port}"
    options = {"port": port or default_port, "timeout": urllib3.Timeout(total=timeout)}
    if parts.scheme == "https":
        pool = urllib3.HTTPSConnectionPool(address, server_hostname=host, assert_hostname=host,
                                           cert_reqs="CERT_REQUIRED", ca_certs=certifi.where(), **options)
    else:
        pool = urllib3.HTTPConnectionPool(address, **options)

    target = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    response = pool.urlopen("GET", target, headers={"Host": host_header, "Accept-Encoding": "identity"},
                            redirect=False, retries=False, assert_same_host=False,
                            preload_content=False, decode_content=False)
    return pool, response


def fetch(url: str, max_bytes: int = MAX_BYTES, deadline: float = DEADLINE_SECONDS) -> FetchResult:
    end = time.monotonic() + deadline

    def remaining():
        left = end - time.monotonic()
        if left <= 0:
            raise FetchError("Fetching took too long")
        return left

    for _ in range(MAX_REDIRECTS + 1):
        pool = response = None
        try:
            pool, response = _open(url, remaining())
            location = response.headers.get("Location")
            if response.status in (301, 302, 303, 307, 308) and location:
                url = urljoin(url, location)
                continue
            if response.status >= 400:
                raise FetchError(f"The website answered with status {response.status}")
            if response.headers.get("Content-Encoding", "identity").lower() != "identity":
                raise FetchError("Compressed responses are not supported")

            content = bytearray()
            while True:
                remaining()
                # read1 returns what has arrived, so a trickling server cannot outlast the deadline
                chunk = response.read1(65536)
                if not chunk:
                    break
                content += chunk
                if len(content) > max_bytes:
                    raise FetchError("The page is too large")
            return FetchResult(response.status, bytes(content),
                               response.headers.get("Content-Type", "application/octet-stream"))
        except (urllib3.exceptions.HTTPError, OSError):
            remaining()
            raise FetchError("The website could not be fetched")
        finally:
            if response is not None:
                response.close()
            if pool is not None:
                pool.close()
    raise FetchError("Too many redirects")
