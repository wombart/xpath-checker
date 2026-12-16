import json
from pathlib import Path

import pytest

from xpath_checker import extract, fetch, index, notify, state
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

PAGE_MANY = """<html><body>
<article><a href="/n/a"><h3>A</h3></a></article>
<article><a href="/n/b"><h3>B</h3></a></article>
<article><a href="/n/c"><h3>C</h3></a></article>
<article><a href="/n/d"><h3>D</h3></a></article>
<article><a href="/n/e"><h3>E</h3></a></article>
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


def _run(tmp_path: Path, *, dry_run: bool = False, **options: object) -> int:
    settings: dict[str, object] = {"notifications": False, "sleep": lambda _seconds: None}
    settings.update(options)
    return run(
        sites_dir=tmp_path / "sites",
        state_dir=tmp_path / "state",
        docs_dir=tmp_path / "docs",
        dry_run=dry_run,
        **settings,  # type: ignore[arg-type]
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

    assert _run(tmp_path) == 0  # still failing, but not newly: fail_on="new"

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


def test_implausible_drop_fails_without_publishing_removals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _prepare(tmp_path, monkeypatch, PAGE_MANY)
    _run(tmp_path)
    feed_path = tmp_path / "docs" / "feeds" / "demo.xml"
    feed_before = feed_path.read_bytes()
    _serve(monkeypatch, PAGE_V1)
    capsys.readouterr()

    assert _run(tmp_path) == 1

    error = capsys.readouterr().err
    assert "dropped from 5 to 1" in error
    assert "max_drop_ratio" in error
    assert feed_path.read_bytes() == feed_before
    stored = json.loads((tmp_path / "state" / "demo.json").read_text(encoding="utf-8"))
    assert stored["status"] == "error"
    assert "/n/a" in stored["watches"]["main"]


def test_implausible_growth_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _prepare(tmp_path, monkeypatch)
    _run(tmp_path)
    _serve(monkeypatch, PAGE_MANY)
    capsys.readouterr()

    assert _run(tmp_path) == 1

    assert "grew from 1 to 5" in capsys.readouterr().err


def test_guard_can_be_relaxed_per_watch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sites = tmp_path / "sites"
    sites.mkdir()
    (sites / "demo.yml").write_text(SITE_YML + "    max_drop_ratio: 1.0\n", encoding="utf-8")
    _serve(monkeypatch, PAGE_MANY)
    _run(tmp_path)

    _serve(monkeypatch, PAGE_V1)

    assert _run(tmp_path) == 0


def test_unexpected_error_in_one_site_does_not_stop_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    sites = _prepare(tmp_path, monkeypatch)
    (sites / "other.yml").write_text(SITE_YML, encoding="utf-8")
    real_parse = extract.parse_document
    calls = {"count": 0}

    def flaky(page: str):
        calls["count"] += 1
        if calls["count"] == 1:
            raise ValueError("boom")
        return real_parse(page)

    monkeypatch.setattr(extract, "parse_document", flaky)

    assert _run(tmp_path) == 1

    assert "unexpected ValueError: boom" in capsys.readouterr().err
    assert (tmp_path / "state" / "demo.json").exists()
    assert (tmp_path / "state" / "other.json").exists()


def test_feed_failure_keeps_the_snapshot_so_the_change_is_reported_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _prepare(tmp_path, monkeypatch)
    _run(tmp_path)
    feed_path = tmp_path / "docs" / "feeds" / "demo.xml"
    feed_path.write_text("<rss><channel>", encoding="utf-8")
    _serve(monkeypatch, PAGE_V2)
    capsys.readouterr()

    assert _run(tmp_path) == 1

    stored = json.loads((tmp_path / "state" / "demo.json").read_text(encoding="utf-8"))
    assert "/n/two" not in stored["watches"]["main"]

    feed_path.unlink()
    capsys.readouterr()

    assert _run(tmp_path) == 0
    assert "1 added" in capsys.readouterr().out


def test_index_failure_makes_the_run_fail(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _prepare(tmp_path, monkeypatch)

    def broken(*args: object, **kwargs: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(index, "write", broken)

    assert _run(tmp_path) == 1
    assert "cannot write the index page" in capsys.readouterr().err


def test_unreadable_state_is_reported_and_left_untouched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _prepare(tmp_path, monkeypatch)
    state_path = tmp_path / "state" / "demo.json"
    state_path.parent.mkdir()
    corrupt = '<<<<<<< HEAD\n{"version": 1}\n'
    state_path.write_text(corrupt, encoding="utf-8")

    assert _run(tmp_path) == 1
    assert _run(tmp_path) == 1

    assert state_path.read_text(encoding="utf-8") == corrupt
    assert "cannot read state" in capsys.readouterr().err


def test_state_write_failure_does_not_stop_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    sites = _prepare(tmp_path, monkeypatch)
    (sites / "broken.yml").write_text("url: not-a-url\nwatches:\n  main:\n    xpath: //a\n")

    def broken(*args: object, **kwargs: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(state, "save_state", broken)

    assert _run(tmp_path) == 1

    error = capsys.readouterr().err
    assert "broken: FAILED" in error
    assert "cannot write state: disk full" in error
    assert "demo: FAILED" in error


def test_links_resolve_against_the_final_url_after_redirects(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _prepare(tmp_path, monkeypatch)
    monkeypatch.setattr(
        fetch, "fetch_site", lambda site, **kwargs: ("https://www.example.org/de/news", PAGE_V1)
    )

    assert _run(tmp_path) == 0

    stored = json.loads((tmp_path / "state" / "demo.json").read_text(encoding="utf-8"))
    assert stored["watches"]["main"]["/n/one"]["link"] == "https://www.example.org/n/one"


def test_fail_on_any_keeps_failing_while_a_site_stays_down(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _prepare(tmp_path, monkeypatch)
    _run(tmp_path)
    _fail(monkeypatch)

    assert _run(tmp_path) == 1
    assert _run(tmp_path) == 0
    assert _run(tmp_path, fail_on="any") == 1


def test_notification_file_stages_the_summary_instead_of_sending(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _prepare(tmp_path, monkeypatch)
    pending = tmp_path / "pending.json"
    sent: list[str] = []
    monkeypatch.setattr(notify, "notify_from_env", lambda title, *args: sent.append(title))
    _run(tmp_path, notifications=True, notification_file=pending)
    _serve(monkeypatch, PAGE_V2)

    _run(tmp_path, notifications=True, notification_file=pending)

    assert sent == []
    assert notify.read_pending(pending)[0] == "xpath-checker: 1 added"  # type: ignore[index]

    _run(tmp_path, notifications=True, notification_file=pending)

    assert not pending.exists()  # nothing new: a stale summary must not be sent later


def test_politeness_delay_only_applies_to_the_same_host(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sites = _prepare(tmp_path, monkeypatch)
    (sites / "same-host.yml").write_text(SITE_YML, encoding="utf-8")
    (sites / "other-host.yml").write_text(
        SITE_YML.replace("example.com", "example.org"), encoding="utf-8"
    )
    waits: list[float] = []

    run(
        sites_dir=sites,
        state_dir=tmp_path / "state",
        docs_dir=tmp_path / "docs",
        notifications=False,
        sleep=waits.append,
        clock=lambda: 100.0,
    )

    assert waits == [1.0]


def test_baseline_must_satisfy_min_items(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    sites = tmp_path / "sites"
    sites.mkdir()
    (sites / "demo.yml").write_text(SITE_YML + "    min_items: 2\n", encoding="utf-8")
    _serve(monkeypatch, PAGE_V1)

    assert _run(tmp_path) == 1

    error = capsys.readouterr().err
    assert "below min_items 2" in error
    assert "lower 'min_items'" in error
    assert not (tmp_path / "docs" / "feeds" / "demo.xml").exists()
    stored = json.loads((tmp_path / "state" / "demo.json").read_text(encoding="utf-8"))
    assert stored["status"] == "error"
    assert stored["watches"] == {}


def test_feed_write_failure_is_reported_once_and_notifies_on_recovery(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _prepare(tmp_path, monkeypatch)
    _run(tmp_path)
    feed_path = tmp_path / "docs" / "feeds" / "demo.xml"
    feed_path.write_text("<rss><channel>", encoding="utf-8")
    _serve(monkeypatch, PAGE_V2)
    pending = tmp_path / "pending.json"
    capsys.readouterr()

    assert _run(tmp_path, notifications=True, notification_file=pending) == 1

    stored = json.loads((tmp_path / "state" / "demo.json").read_text(encoding="utf-8"))
    assert stored["status"] == "error"
    assert "/n/one" in stored["watches"]["main"]
    assert "/n/two" not in stored["watches"]["main"]
    staged = notify.read_pending(pending)
    assert staged is not None
    title, message, _url = staged
    assert "site(s) failed" in title
    assert "added" not in title
    assert "+ Two" not in message

    before = (tmp_path / "state" / "demo.json").read_bytes()
    assert _run(tmp_path, notifications=True, notification_file=pending) == 0
    assert (tmp_path / "state" / "demo.json").read_bytes() == before
    assert not pending.exists()

    feed_path.unlink()
    capsys.readouterr()
    assert _run(tmp_path, notifications=True, notification_file=pending) == 0
    assert "1 added" in capsys.readouterr().out
    staged = notify.read_pending(pending)
    assert staged is not None
    title, message, _url = staged
    assert "recovered" in title
    assert "1 added" in title
    assert "+ Two" in message
    stored = json.loads((tmp_path / "state" / "demo.json").read_text(encoding="utf-8"))
    assert stored["status"] == "ok"


def test_write_failure_during_recovery_is_not_announced_as_recovered(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _prepare(tmp_path, monkeypatch)
    _run(tmp_path)
    _fail(monkeypatch)
    assert _run(tmp_path) == 1

    _serve(monkeypatch, PAGE_V2)
    feed_path = tmp_path / "docs" / "feeds" / "demo.xml"
    feed_path.write_text("<rss><channel>", encoding="utf-8")
    pending = tmp_path / "pending.json"

    _run(tmp_path, notifications=True, notification_file=pending)

    assert not pending.exists()
    stored = json.loads((tmp_path / "state" / "demo.json").read_text(encoding="utf-8"))
    assert stored["status"] == "error"
    assert "/n/one" in stored["watches"]["main"]


def test_notifications_disambiguate_sites_with_the_same_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sites = tmp_path / "sites"
    sites.mkdir()
    named = "name: Same\n" + SITE_YML
    (sites / "demo.yml").write_text(named, encoding="utf-8")
    (sites / "other.yml").write_text(named.replace("example.com", "example.org"), encoding="utf-8")
    _serve(monkeypatch, PAGE_V1)
    _run(tmp_path)

    _serve(monkeypatch, PAGE_V2)
    sent: list[tuple[str, str]] = []
    monkeypatch.setattr(
        notify,
        "notify_from_env",
        lambda title, message, url: sent.append((title, message)) or True,
    )

    assert _run(tmp_path, notifications=True) == 0

    assert len(sent) == 1
    message = sent[0][1]
    assert "Same (demo)" in message
    assert "Same (other)" in message


def test_notification_exception_does_not_fail_the_run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _prepare(tmp_path, monkeypatch)
    _run(tmp_path)
    _serve(monkeypatch, PAGE_V2)

    def boom(*args: object, **kwargs: object) -> bool:
        raise RuntimeError("boom")

    monkeypatch.setattr(notify, "notify_from_env", boom)

    assert _run(tmp_path, notifications=True) == 0
    assert "warning: Pushover notification failed" in capsys.readouterr().err
