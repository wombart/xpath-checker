"""Fetching watched pages over plain HTTP."""

from __future__ import annotations

import time
from collections.abc import Callable

import httpx

from .config import Site

RETRIES = 2
BACKOFF_SECONDS = 1.0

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


def _fetch_with_retries(http: httpx.Client, site: Site, sleep: Sleep) -> tuple[str, str]:
    last_error = "unknown error"
    for attempt in range(RETRIES + 1):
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
                return str(response.url), response.text
            last_error = f"HTTP {response.status_code}"
            if response.status_code < 500 and response.status_code != 429:
                raise FetchError(f"{site.url}: {last_error}")

        if attempt < RETRIES:
            sleep(BACKOFF_SECONDS * (2**attempt))

    raise FetchError(f"{site.url}: giving up after {RETRIES + 1} attempts ({last_error})")
