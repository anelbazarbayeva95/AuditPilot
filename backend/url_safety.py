"""SSRF guard for user-supplied audit URLs and everything fetched on their behalf.

The audit drives a server-side headless browser to whatever URL a caller
submits, and the AI-suggestion pass downloads images that page links to.
Without a check, either could be pointed at an internal service, a cloud
metadata endpoint (169.254.169.254) or localhost: classic SSRF.

Three layers use the same rule (http/https only, every resolved address
must be public):

- `ensure_public_url()`: the submitted URL, checked first in
  `scraper.scrape_website()` before any browser starts.
- `guard_browser_context()`: a request filter on the Playwright contexts used
  by the scraper and screenshot capture. It checks every request those
  browsers make, so a public page that redirects to an internal address, or
  embeds one as a sub-resource, is blocked too.
- `fetch_public()`: server-side HTTP fetches (the AI alt-text pass). It
  follows redirects by hand so each hop is checked, and stops reading at a
  size cap instead of buffering whatever the server sends.

Known limitations: the check resolves DNS before the connection is made, so
a host rebound to a private address in between (DNS rebinding) could slip
through. Lighthouse launches its own Chrome, which this filter doesn't
reach; it's only ever pointed at a URL the scrape already loaded.

Error messages say what kind of address was refused, never which internal
address a host resolved to, so the guard can't be used to map a network.
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import socket
from typing import Optional
from urllib.parse import urljoin, urlsplit

import httpx

logger = logging.getLogger(__name__)

_ALLOWED_SCHEMES = {"http", "https"}


class UnsafeURLError(Exception):
    """Raised when a URL is rejected as unsafe to fetch server-side."""


async def ensure_public_url(url: str) -> None:
    """Raises UnsafeURLError unless `url` is http(s) and resolves only to public IPs.

    DNS resolution failure is treated as unsafe (fails closed) rather than
    silently letting the request through.
    """
    parts = urlsplit(url)
    if parts.scheme not in _ALLOWED_SCHEMES:
        raise UnsafeURLError(f"URL scheme '{parts.scheme}' is not allowed; use http or https")

    host = parts.hostname
    if not host:
        raise UnsafeURLError("URL has no hostname")
    await _ensure_public_host(host)


async def _ensure_public_host(host: str) -> None:
    try:
        # getaddrinfo is blocking, so run it off the event loop.
        infos = await asyncio.get_running_loop().run_in_executor(
            None, socket.getaddrinfo, host, None
        )
    except socket.gaierror as exc:
        raise UnsafeURLError(f"Could not resolve host '{host}'") from exc

    resolved_ips = {info[4][0] for info in infos}
    if not resolved_ips:
        raise UnsafeURLError(f"Could not resolve host '{host}'")

    for raw_ip in resolved_ips:
        # IPv6 scope ids (e.g. "%eth0") aren't valid input to ip_address().
        ip = ipaddress.ip_address(raw_ip.split("%", 1)[0])
        if not ip.is_global:
            logger.warning("url_safety.blocked host=%s ip=%s", host, ip)
            raise UnsafeURLError(
                f"Host '{host}' points to a private or internal network address, "
                "so it can't be audited"
            )


async def guard_browser_context(context) -> None:
    """Abort any request a Playwright browser context makes to a non-public host.

    Covers redirects of the main page and every sub-resource. Results are
    cached per host for the life of the context, so each host is resolved
    once. data:, blob: and about: URLs never leave the browser and pass.
    """
    verdicts: dict[str, Optional[str]] = {}

    async def _check(route) -> None:
        url = route.request.url
        parts = urlsplit(url)
        if parts.scheme in ("data", "blob", "about"):
            await route.continue_()
            return
        host = parts.hostname or ""
        if host not in verdicts:
            try:
                if parts.scheme not in _ALLOWED_SCHEMES:
                    raise UnsafeURLError(f"scheme {parts.scheme} not allowed")
                await _ensure_public_host(host)
                verdicts[host] = None
            except UnsafeURLError as exc:
                verdicts[host] = str(exc)
        if verdicts[host] is None:
            await route.continue_()
        else:
            logger.warning("url_safety.browser_request_blocked url=%s", url[:200])
            await route.abort("blockedbyclient")

    await context.route("**/*", _check)


async def fetch_public(
    client: httpx.AsyncClient,
    url: str,
    *,
    max_bytes: int,
    max_redirects: int = 3,
) -> tuple[bytes, str]:
    """GET `url`, checking every redirect hop, and read at most `max_bytes`.

    Returns (body, content_type). Raises UnsafeURLError for a refused hop and
    ValueError for too many redirects or an oversized body. `client` must not
    follow redirects itself; this function does it so each hop is checked.
    """
    current = url
    for _ in range(max_redirects + 1):
        await ensure_public_url(current)
        async with client.stream("GET", current, follow_redirects=False) as response:
            if response.is_redirect:
                location = response.headers.get("location")
                if not location:
                    raise ValueError("redirect without a Location header")
                current = urljoin(current, location)
                continue
            response.raise_for_status()
            declared = response.headers.get("content-length")
            if declared and declared.isdigit() and int(declared) > max_bytes:
                raise ValueError("response too large")
            chunks: list[bytes] = []
            size = 0
            async for chunk in response.aiter_bytes():
                size += len(chunk)
                if size > max_bytes:
                    raise ValueError("response too large")
                chunks.append(chunk)
            content_type = response.headers.get("content-type", "").split(";")[0].strip()
            return b"".join(chunks), content_type
    raise ValueError("too many redirects")
