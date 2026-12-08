"""Unit tests for the SSRF guard in url_safety.py. DNS resolution is mocked —
no real network access required."""

from __future__ import annotations

import socket

import httpx
import pytest

from url_safety import UnsafeURLError, ensure_public_url, fetch_public, guard_browser_context


def _mock_getaddrinfo(monkeypatch, *ips: str) -> None:
    def fake_getaddrinfo(host, port):
        return [(socket.AF_INET, socket.SOCK_STREAM, 0, "", (ip, 0)) for ip in ips]

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)


async def test_public_ip_allowed(monkeypatch):
    _mock_getaddrinfo(monkeypatch, "93.184.216.34")
    await ensure_public_url("https://example.com")  # does not raise


@pytest.mark.parametrize(
    "ip",
    [
        "10.0.0.5",  # RFC1918 private
        "192.168.1.1",  # RFC1918 private
        "127.0.0.1",  # loopback
        "169.254.169.254",  # link-local / cloud metadata
        "::1",  # IPv6 loopback
        "fd00::1",  # IPv6 unique local
    ],
)
async def test_non_public_ip_rejected(monkeypatch, ip):
    _mock_getaddrinfo(monkeypatch, ip)
    with pytest.raises(UnsafeURLError, match="private or internal") as excinfo:
        await ensure_public_url("https://internal.example")
    # The refusal names the host the caller gave, never the internal address.
    assert ip not in str(excinfo.value)


async def test_any_resolved_ip_being_private_is_enough_to_reject(monkeypatch):
    # A hostname resolving to a mix of public and private IPs is still unsafe —
    # nothing guarantees Playwright's own connection picks the public one.
    _mock_getaddrinfo(monkeypatch, "93.184.216.34", "127.0.0.1")
    with pytest.raises(UnsafeURLError):
        await ensure_public_url("https://mixed.example")


async def test_non_http_scheme_rejected(monkeypatch):
    def fail_if_called(*args, **kwargs):
        raise AssertionError("DNS should not be resolved for a rejected scheme")

    monkeypatch.setattr(socket, "getaddrinfo", fail_if_called)
    with pytest.raises(UnsafeURLError, match="scheme"):
        await ensure_public_url("file:///etc/passwd")


async def test_missing_hostname_rejected():
    with pytest.raises(UnsafeURLError, match="hostname"):
        await ensure_public_url("http:///path")


async def test_dns_failure_fails_closed(monkeypatch):
    def fake_getaddrinfo(host, port):
        raise socket.gaierror("name resolution failed")

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
    with pytest.raises(UnsafeURLError, match="Could not resolve"):
        await ensure_public_url("https://does-not-resolve.example")



def _mock_dns(monkeypatch, table: dict[str, str]) -> None:
    def fake_getaddrinfo(host, port):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (table[host], 0))]

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)


class TestFetchPublic:
    async def test_follows_a_public_redirect_and_returns_the_body(self, monkeypatch):
        _mock_dns(monkeypatch, {"a.example": "93.184.216.34", "b.example": "93.184.216.35"})

        def handler(request):
            if request.url.host == "a.example":
                return httpx.Response(302, headers={"location": "https://b.example/img.png"})
            return httpx.Response(200, content=b"PNG", headers={"content-type": "image/png"})

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            body, ctype = await fetch_public(client, "https://a.example/x", max_bytes=100)
        assert (body, ctype) == (b"PNG", "image/png")

    async def test_redirect_to_a_private_address_is_refused(self, monkeypatch):
        _mock_dns(monkeypatch, {"a.example": "93.184.216.34", "metadata.internal": "169.254.169.254"})
        fetched = []

        def handler(request):
            fetched.append(request.url.host)
            return httpx.Response(302, headers={"location": "http://metadata.internal/latest"})

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            with pytest.raises(UnsafeURLError):
                await fetch_public(client, "https://a.example/x", max_bytes=100)
        assert fetched == ["a.example"]  # the internal host was never requested

    async def test_body_over_the_cap_is_refused_while_reading(self, monkeypatch):
        _mock_dns(monkeypatch, {"a.example": "93.184.216.34"})

        def handler(request):
            return httpx.Response(200, content=b"x" * 500)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            with pytest.raises(ValueError, match="too large"):
                await fetch_public(client, "https://a.example/x", max_bytes=100)


class _FakeRequest:
    def __init__(self, url):
        self.url = url


class _FakeRoute:
    def __init__(self, url):
        self.request = _FakeRequest(url)
        self.outcome = None

    async def continue_(self):
        self.outcome = "continued"

    async def abort(self, reason):
        self.outcome = f"aborted:{reason}"


class _FakeContext:
    async def route(self, pattern, handler):
        self.handler = handler


async def test_browser_guard_blocks_private_requests_and_allows_public(monkeypatch):
    _mock_dns(monkeypatch, {"cdn.example": "93.184.216.34", "router.lan": "192.168.0.1"})
    context = _FakeContext()
    await guard_browser_context(context)

    outcomes = {}
    for url in ["https://cdn.example/app.js", "http://router.lan/admin", "data:image/png;base64,AA"]:
        route = _FakeRoute(url)
        await context.handler(route)
        outcomes[url] = route.outcome
    assert outcomes == {
        "https://cdn.example/app.js": "continued",
        "http://router.lan/admin": "aborted:blockedbyclient",
        "data:image/png;base64,AA": "continued",
    }
