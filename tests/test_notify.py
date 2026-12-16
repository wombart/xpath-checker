from dataclasses import dataclass

import httpx
import pytest

from xpath_checker.diff import Change
from xpath_checker.notify import (
    MAX_MESSAGE_CHARS,
    PUSHOVER_URL,
    NotifyError,
    SiteChange,
    compose,
    is_web_url,
    notify_from_env,
    pages_url_from_env,
    send,
)


def _change(title: str, kind: str = "added", watch: str = "main") -> Change:
    return Change(
        watch=watch,
        type=kind,  # type: ignore[arg-type]
        item_id=title,
        title=title,
        link=None,
        content_hash=f"hash-{title}",
    )


def test_says_nothing_when_there_is_nothing_to_report() -> None:
    assert compose(changes=[], errors=[], recoveries=[]) is None


def test_groups_changes_per_site_and_watch() -> None:
    changes = [
        SiteChange(site="Demo", watch="main", change=_change("A")),
        SiteChange(site="Demo", watch="main", change=_change("B", "modified")),
        SiteChange(site="Demo", watch="ticker", change=_change("C")),
    ]

    composed = compose(changes=changes, errors=[], recoveries=[])

    assert composed is not None
    title, message = composed
    assert "2 added, 1 modified" in title
    assert "Demo" in message
    assert "main: 1 added, 1 modified" in message
    assert "ticker: 1 added" in message


def test_message_fits_pushover_limit_and_reports_the_rest() -> None:
    changes = [
        SiteChange(
            site=f"Site {site:02d}",
            watch="main",
            change=_change(f"{site:02d}-{index} " + "x" * 80),
        )
        for site in range(12)
        for index in range(3)
    ]

    composed = compose(changes=changes, errors=[], recoveries=[])

    assert composed is not None
    _title, message = composed
    assert len(message) <= MAX_MESSAGE_CHARS
    assert "more change(s)" in message


def test_errors_and_recoveries_are_announced() -> None:
    composed = compose(changes=[], errors=["Demo: HTTP 500"], recoveries=["Other"])

    assert composed is not None
    title, message = composed
    assert "1 site(s) failed" in title
    assert "1 recovered" in title
    assert "! Demo: HTTP 500" in message
    assert "ok again: Other" in message


def test_failures_cut_by_the_length_limit_are_counted() -> None:
    errors = [f"Site {index}: " + "x" * 150 for index in range(10)]

    composed = compose(changes=[], errors=errors, recoveries=[])

    assert composed is not None
    _title, message = composed
    assert len(message) <= MAX_MESSAGE_CHARS
    shown = message.count("\n! ") + message.startswith("! ")
    assert message.endswith(f"…+{10 - shown} more failed site(s)")


def test_send_posts_a_summary_to_pushover(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, object] = {}

    class Response:
        status_code = 200
        text = ""

    def fake_post(url: str, data: dict[str, str], timeout: float) -> Response:
        captured.update(url=url, data=data, timeout=timeout)
        return Response()

    monkeypatch.setattr("xpath_checker.notify.httpx.post", fake_post)

    send(token="token", user="user", title="Title", message="Message", url="https://example.com/")

    assert captured["url"] == PUSHOVER_URL
    data = captured["data"]
    assert data["token"] == "token"
    assert data["message"] == "Message"
    assert data["url_title"] == "Open feeds"


def test_send_raises_when_pushover_rejects_the_message(monkeypatch: pytest.MonkeyPatch) -> None:
    class Response:
        status_code = 400
        text = '{"errors":["user identifier is invalid"]}'

    monkeypatch.setattr("xpath_checker.notify.httpx.post", lambda *args, **kwargs: Response())

    with pytest.raises(NotifyError, match="HTTP 400"):
        send(token="token", user="user", title="Title", message="Message")


def test_notify_from_env_skips_without_secrets(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("PUSHOVER_TOKEN", raising=False)
    monkeypatch.delenv("PUSHOVER_USER", raising=False)

    assert notify_from_env("Title", "Message", None) is False

    assert "skipping Pushover notification" in capsys.readouterr().err


def test_notify_from_env_logs_successful_delivery(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("PUSHOVER_TOKEN", "token")
    monkeypatch.setenv("PUSHOVER_USER", "user")
    monkeypatch.setattr("xpath_checker.notify.httpx.post", lambda *args, **kwargs: _response(200))

    assert notify_from_env("Title", "Message", None) is True

    assert "sent Pushover summary: Title" in capsys.readouterr().err


@dataclass
class _Response:
    status_code: int
    text: str = ""


def _response(status_code: int) -> _Response:
    return _Response(status_code)


def test_send_retries_server_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    statuses = [503, 200]
    calls: list[int] = []
    waits: list[float] = []

    def fake_post(*args: object, **kwargs: object) -> object:
        calls.append(1)
        return _response(statuses[len(calls) - 1])

    monkeypatch.setattr("xpath_checker.notify.httpx.post", fake_post)

    send(token="t", user="u", title="T", message="M", sleep=waits.append)

    assert len(calls) == 2
    assert waits == [1.0]


def test_send_does_not_retry_client_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []

    def fake_post(*args: object, **kwargs: object) -> object:
        calls.append(1)
        return _response(400)

    monkeypatch.setattr("xpath_checker.notify.httpx.post", fake_post)

    with pytest.raises(NotifyError):
        send(token="t", user="u", title="T", message="M", sleep=lambda _seconds: None)

    assert len(calls) == 1


def test_send_gives_up_after_all_attempts(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []
    waits: list[float] = []

    def fake_post(*args: object, **kwargs: object) -> object:
        calls.append(1)
        return _response(500)

    monkeypatch.setattr("xpath_checker.notify.httpx.post", fake_post)

    with pytest.raises(NotifyError, match="HTTP 500"):
        send(token="t", user="u", title="T", message="M", sleep=waits.append)

    assert len(calls) == 3
    assert waits == [1.0, 2.0]


def test_send_retries_network_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []
    waits: list[float] = []

    def fake_post(*args: object, **kwargs: object) -> object:
        calls.append(1)
        if len(calls) == 1:
            raise httpx.HTTPError("network down")
        return _response(200)

    monkeypatch.setattr("xpath_checker.notify.httpx.post", fake_post)

    send(token="t", user="u", title="T", message="M", sleep=waits.append)

    assert len(calls) == 2
    assert waits == [1.0]


def test_send_retries_rate_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    statuses = [429, 200]
    calls: list[int] = []
    waits: list[float] = []

    def fake_post(*args: object, **kwargs: object) -> object:
        calls.append(1)
        return _response(statuses[len(calls) - 1])

    monkeypatch.setattr("xpath_checker.notify.httpx.post", fake_post)

    send(token="t", user="u", title="T", message="M", sleep=waits.append)

    assert len(calls) == 2
    assert waits == [1.0]


@pytest.mark.parametrize(
    ("value", "valid"),
    [
        ("https://example.com/", True),
        ("http://example.com/feeds", True),
        ("https://", False),
        ("https://exa mple.com/", False),
        ("example.com", False),
        ("ftp://example.com/", False),
        ("", False),
    ],
)
def test_web_url_requires_a_host(value: str, valid: bool) -> None:
    assert is_web_url(value) is valid


def test_pages_url_from_env_ignores_a_hostless_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FEED_INDEX_URL", "https://")

    assert pages_url_from_env() is None


def test_send_ignores_a_hostless_url(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, object] = {}

    def fake_post(url: str, data: dict[str, str], timeout: float) -> object:
        captured.update(url=url, data=data)
        return _response(200)

    monkeypatch.setattr("xpath_checker.notify.httpx.post", fake_post)

    send(token="t", user="u", title="T", message="M", url="https://")

    assert "url" not in captured["data"]  # type: ignore[operator]
