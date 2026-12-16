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


def _valid_payload() -> dict:
    return {
        "version": 1,
        "slug": "demo",
        "status": "ok",
        "consecutive_failures": 0,
        "watches": {"main": {"a": {"hash": "h", "title": "A", "link": None}}},
    }


@pytest.mark.parametrize(
    ("mutate", "needle"),
    [
        (lambda data: data.update(status="broken"), "'status' must be one of"),
        (lambda data: data.update(consecutive_failures=-1), "non-negative integer"),
        (lambda data: data.update(consecutive_failures=True), "non-negative integer"),
        (lambda data: data.update(consecutive_failures="2"), "non-negative integer"),
        (lambda data: data.update(version=1.0), "unsupported state version"),
        (lambda data: data.update(slug=""), "'slug' must be a non-empty string"),
        (
            lambda data: data["watches"]["main"].update(a="not-an-object"),
            "must be an object",
        ),
        (
            lambda data: data["watches"]["main"].update(a={"title": "no hash"}),
            ".hash' must be a non-empty string",
        ),
        (
            lambda data: data["watches"]["main"].update(a={"hash": "h", "title": 3}),
            ".title' must be a string",
        ),
        (
            lambda data: data["watches"]["main"].update(a={"hash": "h", "link": 3}),
            ".link' must be a string or null",
        ),
    ],
)
def test_rejects_malformed_state(tmp_path: Path, mutate, needle: str) -> None:
    payload = _valid_payload()
    mutate(payload)
    path = tmp_path / "demo.json"
    path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(StateError, match=needle):
        load_state(path)
