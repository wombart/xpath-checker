"""Fetching watched pages over plain HTTP."""

from __future__ import annotations

import codecs
import re
import time
from collections.abc import Callable

import httpx

from .config import Site

RETRIES = 2
BACKOFF_SECONDS = 1.0
MAX_RETRY_AFTER_SECONDS = 60.0
CHARSET_SNIFF_BYTES = 4096

BOMS = (
    (codecs.BOM_UTF8, "utf-8-sig"),
    (codecs.BOM_UTF16_LE, "utf-16"),
    (codecs.BOM_UTF16_BE, "utf-16"),
)
META_CHARSET_RE = re.compile(r"""charset\s*=\s*["']?\s*([A-Za-z0-9_.:-]+)""", re.IGNORECASE)

Sleep = Callable[[float], None]


class FetchError(Exception):
    """Raised when a page cannot be retrieved."""


def fetch_site(
    site: Site,
    *,
    client: httpx.Client | None = None,
    sleep: Sleep = time.sleep,
) -> tuple[str, str]:
    """Return the final URL and HTML of `site`, retrying transient failures."""
    own_client = client is None
    http = client or httpx.Client()
    try:
        return _fetch_with_retries(http, site, sleep)
    finally:
        if own_client:
            http.close()


def decode_body(content: bytes, header_charset: str | None = None) -> str:
    """Decode HTML bytes the way a browser would: BOM, header, meta tag, then guesses."""
    for bom, encoding in BOMS:
        if content.startswith(bom):
            return content.decode(encoding)

    for candidate in (header_charset, _meta_charset(content), "utf-8"):
        if not candidate:
            continue
        try:
            return content.decode(candidate)
        except (UnicodeDecodeError, LookupError):
            continue

    try:
        return content.decode("cp1252")
    except UnicodeDecodeError:
        return content.decode("utf-8", errors="replace")


def _meta_charset(content: bytes) -> str | None:
    head = content[:CHARSET_SNIFF_BYTES].decode("latin-1", errors="ignore")
    match = META_CHARSET_RE.search(head)
    return match.group(1) if match else None


def _retry_after(response: httpx.Response) -> float | None:
    value = response.headers.get("retry-after", "").strip()
    if not value:
        return None
    try:
        seconds = float(value)
    except ValueError:
        return None
    return min(max(seconds, 0.0), MAX_RETRY_AFTER_SECONDS)


def _server_hint(response: httpx.Response) -> str:
    """Name the server that answered, which usually identifies the WAF in front."""
    server = response.headers.get("server", "").strip()
    return f" from {server}" if server else ""


def _fetch_with_retries(http: httpx.Client, site: Site, sleep: Sleep) -> tuple[str, str]:
    last_error = "unknown error"
    for attempt in range(RETRIES + 1):
        retry_after: float | None = None
        try:
            response = http.get(
                site.url,
                headers=site.request_headers,
                timeout=site.timeout,
                follow_redirects=True,
            )
        except httpx.HTTPError as exc:
            last_error = f"{type(exc).__name__}: {exc}"
        else:
            if response.status_code < 400:
                return str(response.url), decode_body(response.content, response.charset_encoding)
            last_error = f"HTTP {response.status_code}{_server_hint(response)}"
            if response.status_code < 500 and response.status_code != 429:
                raise FetchError(f"{site.url}: {last_error}")
            retry_after = _retry_after(response)

        if attempt < RETRIES:
            sleep(retry_after if retry_after is not None else BACKOFF_SECONDS * (2**attempt))

    raise FetchError(f"{site.url}: giving up after {RETRIES + 1} attempts ({last_error})")
