import json
from pathlib import Path

import pytest

from xpath_checker.state import SiteState, StateError, load_state, save_state


def test_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "demo.json"
    original = SiteState(
        slug="demo",
        watches={"main": {"a": {"hash": "h", "title": "A", "link": None}}},
        status="error",
        consecutive_failures=2,
    )

    save_state(path, original)
    loaded = load_state(path)

    assert loaded is not None
    assert loaded.slug == "demo"
    assert loaded.status == "error"
    assert loaded.consecutive_failures == 2
    assert loaded.items("main") == {"a": {"hash": "h", "title": "A", "link": None}}


def test_missing_file_is_not_an_error(tmp_path: Path) -> None:
    assert load_state(tmp_path / "absent.json") is None


def test_unknown_watch_has_no_snapshot(tmp_path: Path) -> None:
    path = tmp_path / "demo.json"
    save_state(path, SiteState(slug="demo"))

    loaded = load_state(path)

    assert loaded is not None
    assert loaded.items("new-watch") is None


def test_unsupported_version_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "demo.json"
    path.write_text(json.dumps({"version": 99, "watches": {}}), encoding="utf-8")

    with pytest.raises(StateError, match="unsupported state version"):
        load_state(path)


def test_corrupt_file_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "demo.json"
    path.write_text("{not json", encoding="utf-8")

    with pytest.raises(StateError, match="cannot read state"):
        load_state(path)
