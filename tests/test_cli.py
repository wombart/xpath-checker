from pathlib import Path

import pytest
from click.testing import CliRunner

from xpath_checker import extract, fetch, notify
from xpath_checker.cli import main
from xpath_checker.config import load_site


def _output(result: object) -> str:
    stderr = getattr(result, "stderr", "") or ""
    return result.output + stderr  # type: ignore[attr-defined]


def test_init_writes_a_configuration_that_validates(tmp_path: Path) -> None:
    result = CliRunner().invoke(
        main,
        ["init", "demo", "--url", "https://example.com/news", "--sites-dir", str(tmp_path)],
    )

    assert result.exit_code == 0
    site = load_site(tmp_path / "demo.yml")
    assert site.url == "https://example.com/news"
    assert "main" in site.watches


@pytest.mark.parametrize(
    ("slug", "url", "expected"),
    [
        ("My Site!", "https://example.com/", "slug"),
        ("../evil", "https://example.com/", "slug"),
        ("demo", "example.com/news", "--url"),
        ("demo", "http://", "--url"),
    ],
)
def test_init_rejects_invalid_slug_or_url(
    tmp_path: Path, slug: str, url: str, expected: str
) -> None:
    result = CliRunner().invoke(main, ["init", slug, "--url", url, "--sites-dir", str(tmp_path)])

    assert result.exit_code != 0
    assert expected in _output(result)
    assert not list(tmp_path.iterdir())


def test_init_refuses_to_overwrite_without_force(tmp_path: Path) -> None:
    (tmp_path / "demo.yml").write_text("url: https://example.com/\n", encoding="utf-8")

    result = CliRunner().invoke(
        main, ["init", "demo", "--url", "https://example.com/", "--sites-dir", str(tmp_path)]
    )

    assert result.exit_code != 0
    assert "already exists" in _output(result)
    assert "--force" in _output(result)


def test_validate_reports_invalid_configuration(tmp_path: Path) -> None:
    (tmp_path / "bad.yml").write_text("url: nope\nwatches: {}\n", encoding="utf-8")

    result = CliRunner().invoke(main, ["validate", "--sites-dir", str(tmp_path)])

    assert result.exit_code == 1
    assert "error: bad.yml" in _output(result)


def test_validate_accepts_a_good_configuration(tmp_path: Path) -> None:
    CliRunner().invoke(
        main, ["init", "demo", "--url", "https://example.com/", "--sites-dir", str(tmp_path)]
    )

    result = CliRunner().invoke(main, ["validate", "--sites-dir", str(tmp_path)])

    assert result.exit_code == 0
    assert "ok: demo" in _output(result)


def test_run_treats_a_missing_sites_directory_as_usage_error(tmp_path: Path) -> None:
    result = CliRunner().invoke(main, ["run", "--sites-dir", str(tmp_path / "missing")])

    assert result.exit_code == 2
    assert "not found" in _output(result)


def test_validate_treats_a_missing_sites_directory_as_usage_error(tmp_path: Path) -> None:
    result = CliRunner().invoke(main, ["validate", "--sites-dir", str(tmp_path / "missing")])

    assert result.exit_code == 2
    assert "not found" in _output(result)


def test_validate_rejects_an_empty_sites_directory(tmp_path: Path) -> None:
    result = CliRunner().invoke(main, ["validate", "--sites-dir", str(tmp_path)])

    assert result.exit_code == 2
    assert "no site configuration found" in _output(result)


def test_validate_fetch_reports_the_failing_site_slug(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "demo.yml").write_text(
        "url: https://example.com/\nwatches:\n  main:\n    xpath: //article\n",
        encoding="utf-8",
    )

    def boom(site: object, **kwargs: object) -> tuple[str, str]:
        raise fetch.FetchError("HTTP 500")

    monkeypatch.setattr(fetch, "fetch_site", boom)

    result = CliRunner().invoke(main, ["validate", "--fetch", "--sites-dir", str(tmp_path)])

    assert result.exit_code == 1
    assert "error: demo: HTTP 500" in _output(result)


def test_validate_fetch_catches_unexpected_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "demo.yml").write_text(
        "url: https://example.com/\nwatches:\n  main:\n    xpath: //article\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(fetch, "fetch_site", lambda site, **kwargs: (site.url, "<html/>"))

    def boom(page: str) -> object:
        raise ValueError("boom")

    monkeypatch.setattr(extract, "parse_document", boom)

    result = CliRunner().invoke(main, ["validate", "--fetch", "--sites-dir", str(tmp_path)])

    assert result.exit_code == 1
    assert "error: demo: unexpected ValueError: boom" in _output(result)


def test_notify_test_requires_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PUSHOVER_TOKEN", raising=False)
    monkeypatch.delenv("PUSHOVER_USER", raising=False)

    result = CliRunner().invoke(main, ["notify-test"])

    assert result.exit_code == 1
    assert "PUSHOVER_TOKEN" in _output(result)


def test_notify_test_sends_the_given_message(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PUSHOVER_TOKEN", "token")
    monkeypatch.setenv("PUSHOVER_USER", "user")
    monkeypatch.delenv("FEED_INDEX_URL", raising=False)
    sent: dict[str, str] = {}

    class Response:
        status_code = 200
        text = ""

    def fake_post(url: str, data: dict[str, str], timeout: float) -> Response:
        sent.update(data)
        return Response()

    monkeypatch.setattr(notify.httpx, "post", fake_post)

    result = CliRunner().invoke(main, ["notify-test", "--title", "Hallo", "--message", "Welt"])

    assert result.exit_code == 0
    assert (sent["title"], sent["message"]) == ("Hallo", "Welt")
    assert "sent Pushover message: Hallo" in _output(result)


def test_notify_test_reports_pushover_rejections(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PUSHOVER_TOKEN", "token")
    monkeypatch.setenv("PUSHOVER_USER", "user")

    class Response:
        status_code = 400
        text = '{"errors":["user identifier is invalid"]}'

    monkeypatch.setattr(notify.httpx, "post", lambda *args, **kwargs: Response())

    result = CliRunner().invoke(main, ["notify-test"])

    assert result.exit_code == 1
    assert "HTTP 400" in _output(result)


def test_notify_test_rejects_an_invalid_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PUSHOVER_TOKEN", "token")
    monkeypatch.setenv("PUSHOVER_USER", "user")

    result = CliRunner().invoke(main, ["notify-test", "--url", "https://"])

    assert result.exit_code == 1
    assert "--url" in _output(result)


def test_notify_send_delivers_a_staged_summary_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pending = tmp_path / "pending.json"
    notify.write_pending(pending, "xpath-checker: 1 added", "Demo\n  main: 1 added", None)
    sent: list[tuple[str, str]] = []

    def fake_notify(title: str, message: str, url: str | None) -> bool:
        sent.append((title, message))
        return True

    monkeypatch.setattr(notify, "notify_from_env", fake_notify)

    first = CliRunner().invoke(main, ["notify-send", str(pending)])
    second = CliRunner().invoke(main, ["notify-send", str(pending)])

    assert (first.exit_code, second.exit_code) == (0, 0)
    assert sent == [("xpath-checker: 1 added", "Demo\n  main: 1 added")]
    assert "nothing to send" in _output(second)
