from pathlib import Path

import pytest

from xpath_checker import fetch
from xpath_checker.run import run

SITE_YML = """
url: https://example.com/news
watches:
  main:
    xpath: //article
    id_xpath: .//h3/ancestor::a/@href
    title_xpath: .//h3//text()
    link_xpath: .//h3/ancestor::a/@href
"""

PAGE_V1 = """<html><body>
<article><a href="/n/one"><h3>One</h3></a></article>
</body></html>
"""

PAGE_V2 = """<html><body>
<article><a href="/n/two"><h3>Two</h3></a></article>
<article><a href="/n/one"><h3>One</h3></a></article>
</body></html>
"""


def _prepare(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, page: str = PAGE_V1) -> Path:
    sites = tmp_path / "sites"
    sites.mkdir()
    (sites / "demo.yml").write_text(SITE_YML, encoding="utf-8")
    _serve(monkeypatch, page)
    return sites


def _serve(monkeypatch: pytest.MonkeyPatch, page: str) -> None:
    monkeypatch.setattr(fetch, "fetch_site", lambda site, **kwargs: (site.url, page))


def _fail(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(site, **kwargs):
        raise fetch.FetchError(f"{site.url}: HTTP 500")

    monkeypatch.setattr(fetch, "fetch_site", boom)


def _run(tmp_path: Path, *, dry_run: bool = False) -> int:
    return run(
        sites_dir=tmp_path / "sites",
        state_dir=tmp_path / "state",
        docs_dir=tmp_path / "docs",
        dry_run=dry_run,
        notifications=False,
        sleep=lambda _seconds: None,
    )


def _snapshot(directory: Path) -> dict[str, bytes]:
    return {
        str(path.relative_to(directory)): path.read_bytes()
        for path in sorted(directory.rglob("*"))
        if path.is_file()
    }


def test_first_run_seeds_baseline_without_reporting_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _prepare(tmp_path, monkeypatch)

    assert _run(tmp_path) == 0

    output = capsys.readouterr()
    assert "1 item(s) seeded as baseline" in output.out
    assert "1 added" not in output.out
    assert (tmp_path / "state" / "demo.json").exists()
    feed_text = (tmp_path / "docs" / "feeds" / "demo.xml").read_text(encoding="utf-8")
    assert "<title>One</title>" in feed_text
    assert "baseline in watch main" in feed_text


def test_unchanged_site_produces_identical_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _prepare(tmp_path, monkeypatch)
    _run(tmp_path)
    first = _snapshot(tmp_path)

    _run(tmp_path)

    assert _snapshot(tmp_path) == first


def test_added_item_is_reported_and_published(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    sites = _prepare(tmp_path, monkeypatch)
    _run(tmp_path)
    capsys.readouterr()

    _serve(monkeypatch, PAGE_V2)
    assert _run(tmp_path) == 0

    output = capsys.readouterr()
    assert "1 added" in output.out
    feed_text = (sites.parent / "docs" / "feeds" / "demo.xml").read_text(encoding="utf-8")
    assert "added in watch main" in feed_text
    assert "<title>Two</title>" in feed_text


def test_failure_keeps_snapshot_and_marks_site_as_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _prepare(tmp_path, monkeypatch)
    _run(tmp_path)
    state_path = tmp_path / "state" / "demo.json"
    before = state_path.read_text(encoding="utf-8")
    _fail(monkeypatch)

    assert _run(tmp_path) == 1

    state_text = state_path.read_text(encoding="utf-8")
    assert '"status": "error"' in state_text
    assert '"consecutive_failures": 1' in state_text
    assert '"/n/one"' in state_text  # the snapshot survived
    assert state_text != before


def test_repeated_failure_does_not_rewrite_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _prepare(tmp_path, monkeypatch)
    _run(tmp_path)
    _fail(monkeypatch)
    _run(tmp_path)
    state_path = tmp_path / "state" / "demo.json"
    after_first_failure = state_path.read_bytes()

    assert _run(tmp_path) == 1

    assert state_path.read_bytes() == after_first_failure


def test_recovery_resets_status(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _prepare(tmp_path, monkeypatch)
    _run(tmp_path)
    _fail(monkeypatch)
    _run(tmp_path)

    _serve(monkeypatch, PAGE_V1)
    assert _run(tmp_path) == 0

    state_text = (tmp_path / "state" / "demo.json").read_text(encoding="utf-8")
    assert '"status": "ok"' in state_text
    assert '"consecutive_failures": 0' in state_text


def test_dry_run_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _prepare(tmp_path, monkeypatch)

    assert _run(tmp_path, dry_run=True) == 0

    assert not (tmp_path / "state").exists()
    assert not (tmp_path / "docs").exists()
    assert "[dry-run]" in capsys.readouterr().out


def test_invalid_configuration_fails_only_that_site(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sites = _prepare(tmp_path, monkeypatch)
    (sites / "broken.yml").write_text("url: not-a-url\nwatches:\n  main:\n    xpath: //a\n")

    assert _run(tmp_path) == 1

    assert (tmp_path / "state" / "demo.json").exists()
    broken = (tmp_path / "state" / "broken.json").read_text(encoding="utf-8")
    assert '"status": "error"' in broken


def test_site_filter_limits_the_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sites = _prepare(tmp_path, monkeypatch)
    (sites / "other.yml").write_text(SITE_YML, encoding="utf-8")

    code = run(
        sites_dir=sites,
        state_dir=tmp_path / "state",
        docs_dir=tmp_path / "docs",
        only=("demo",),
        notifications=False,
        sleep=lambda _seconds: None,
    )

    assert code == 0
    assert (tmp_path / "state" / "demo.json").exists()
    assert not (tmp_path / "state" / "other.json").exists()


def test_unknown_site_filter_is_a_usage_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    sites = _prepare(tmp_path, monkeypatch)

    code = run(
        sites_dir=sites,
        state_dir=tmp_path / "state",
        docs_dir=tmp_path / "docs",
        only=("nope",),
        notifications=False,
        sleep=lambda _seconds: None,
    )

    assert code == 2
    assert "unknown site slug(s): nope" in capsys.readouterr().err
