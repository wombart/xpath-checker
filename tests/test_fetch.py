import httpx
import pytest

from xpath_checker.config import Site
from xpath_checker.fetch import FetchError, fetch_site

SITE = Site(slug="demo", name="Demo", url="https://example.com/news", watches={}, timeout=5.0)


def _client(handler: object) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_returns_final_url_and_body() -> None:
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["user_agent"] = request.headers["user-agent"]
        return httpx.Response(200, text="<html>ok</html>")

    url, body = fetch_site(SITE, client=_client(handler), sleep=lambda _seconds: None)

    assert body == "<html>ok</html>"
    assert url == "https://example.com/news"
    assert seen["user_agent"].startswith("xpath-checker/")


def test_retries_transient_errors_with_backoff() -> None:
    responses = [503, 500, 200]
    calls: list[int] = []
    waits: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(responses[len(calls) - 1], text="fine")

    _url, body = fetch_site(SITE, client=_client(handler), sleep=waits.append)

    assert body == "fine"
    assert len(calls) == 3
    assert waits == [1.0, 2.0]


def test_does_not_retry_client_errors() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(404, text="missing")

    with pytest.raises(FetchError, match="HTTP 404"):
        fetch_site(SITE, client=_client(handler), sleep=lambda _seconds: None)

    assert len(calls) == 1


def test_gives_up_after_all_attempts() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(500, text="boom")

    with pytest.raises(FetchError, match="giving up after 3 attempts"):
        fetch_site(SITE, client=_client(handler), sleep=lambda _seconds: None)

    assert len(calls) == 3


def test_follows_redirects() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/news":
            return httpx.Response(302, headers={"location": "https://example.com/new"})
        return httpx.Response(200, text="moved")

    url, body = fetch_site(SITE, client=_client(handler), sleep=lambda _seconds: None)

    assert body == "moved"
    assert url == "https://example.com/new"
