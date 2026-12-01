import codecs

import httpx
import pytest

from xpath_checker import fetch
from xpath_checker.config import Site
from xpath_checker.fetch import MAX_RETRY_AFTER_SECONDS, FetchError, decode_body, fetch_site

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


def test_decode_body_prefers_the_header_charset() -> None:
    assert decode_body("Grüße".encode(), "utf-8") == "Grüße"


def test_decode_body_uses_the_meta_charset() -> None:
    body = '<meta charset="iso-8859-1"><p>Grüße</p>'.encode("iso-8859-1")

    assert "Grüße" in decode_body(body)


def test_decode_body_falls_back_when_the_header_is_wrong() -> None:
    body = (
        '<meta http-equiv="Content-Type" content="text/html; charset=windows-1252"><p>Grüße</p>'
    ).encode("cp1252")

    assert "Grüße" in decode_body(body, "utf-8")


def test_decode_body_strips_a_utf8_bom() -> None:
    assert decode_body(codecs.BOM_UTF8 + "Grüße".encode()) == "Grüße"


def test_decode_body_falls_back_to_cp1252_without_hints() -> None:
    assert "Grüße" in decode_body("Grüße".encode("cp1252"))


def test_decode_body_replaces_undecodable_bytes() -> None:
    assert decode_body(b"a\x81b") == "a\ufffdb"


def test_retry_after_header_is_used() -> None:
    responses = [
        httpx.Response(429, headers={"retry-after": "30"}),
        httpx.Response(200, text="ok"),
    ]
    waits: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        return responses.pop(0)

    _url, body = fetch_site(SITE, client=_client(handler), sleep=waits.append)

    assert body == "ok"
    assert waits == [30.0]


def test_retry_after_is_capped() -> None:
    responses = [
        httpx.Response(503, headers={"retry-after": "3600"}),
        httpx.Response(200, text="ok"),
    ]
    waits: list[float] = []

    fetch_site(SITE, client=_client(lambda request: responses.pop(0)), sleep=waits.append)

    assert waits == [MAX_RETRY_AFTER_SECONDS]


def test_unparseable_retry_after_falls_back_to_backoff() -> None:
    responses = [
        httpx.Response(503, headers={"retry-after": "soon"}),
        httpx.Response(200, text="ok"),
    ]
    waits: list[float] = []

    fetch_site(SITE, client=_client(lambda request: responses.pop(0)), sleep=waits.append)

    assert waits == [1.0]


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("Wed, 21 Oct 2015 07:28:00 GMT", 0.0),
        ("Fri, 01 Jan 2100 00:00:00 GMT", MAX_RETRY_AFTER_SECONDS),
    ],
)
def test_retry_after_accepts_http_dates(header: str, expected: float) -> None:
    responses = [
        httpx.Response(503, headers={"retry-after": header}),
        httpx.Response(200, text="ok"),
    ]
    waits: list[float] = []

    fetch_site(SITE, client=_client(lambda request: responses.pop(0)), sleep=waits.append)

    assert waits == [expected]


def test_oversized_response_is_rejected_without_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fetch, "MAX_BODY_BYTES", 10)
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(200, content=b"x" * 11)

    with pytest.raises(FetchError, match="exceeds 10 bytes"):
        fetch_site(SITE, client=_client(handler), sleep=lambda _seconds: None)

    assert len(calls) == 1


def test_decode_body_recognises_a_utf32_bom() -> None:
    assert decode_body("Grüße".encode("utf-32")) == "Grüße"


def test_accepts_feed_content_types() -> None:
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["accept"] = request.headers["accept"]
        return httpx.Response(200, text="ok")

    fetch_site(SITE, client=_client(handler), sleep=lambda _seconds: None)

    assert "application/rss+xml" in seen["accept"]
    assert "application/atom+xml" in seen["accept"]


def test_error_names_the_responding_server() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, headers={"server": "myracloud"})

    with pytest.raises(FetchError, match="HTTP 503 from myracloud"):
        fetch_site(SITE, client=_client(handler), sleep=lambda _seconds: None)


def test_follows_redirects() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/news":
            return httpx.Response(302, headers={"location": "https://example.com/new"})
        return httpx.Response(200, text="moved")

    url, body = fetch_site(SITE, client=_client(handler), sleep=lambda _seconds: None)

    assert body == "moved"
    assert url == "https://example.com/new"
