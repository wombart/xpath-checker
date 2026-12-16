import pytest

from xpath_checker.config import Watch
from xpath_checker.extract import Item
from xpath_checker.plausibility import ImplausibleSnapshot, check


def _watch(**overrides: object) -> Watch:
    defaults: dict[str, object] = {"name": "main", "xpath": "//article"}
    defaults.update(overrides)
    return Watch(**defaults)  # type: ignore[arg-type]


def _items(count: int) -> list[Item]:
    return [
        Item(id=f"item-{index}", hash=f"h{index}", title="", link=None) for index in range(count)
    ]


def _stored(count: int) -> dict[str, dict]:
    return {f"item-{index}": {"hash": f"h{index}"} for index in range(count)}


def test_baseline_is_never_checked() -> None:
    check(_watch(), {}, _items(1), slug="demo")


def test_min_items_still_applies_to_the_baseline() -> None:
    with pytest.raises(ImplausibleSnapshot, match="below min_items 4") as excinfo:
        check(_watch(min_items=4), {}, _items(3), slug="demo")

    message = str(excinfo.value)
    assert "lower 'min_items'" in message
    assert "state/" not in message


def test_accepts_a_stable_snapshot() -> None:
    check(_watch(), _stored(12), _items(12), slug="demo")


def test_accepts_small_drops_and_growth() -> None:
    check(_watch(), _stored(12), _items(8), slug="demo")
    check(_watch(), _stored(12), _items(20), slug="demo")


def test_rejects_a_big_drop() -> None:
    with pytest.raises(ImplausibleSnapshot, match="dropped from 12 to 3"):
        check(_watch(), _stored(12), _items(3), slug="demo")


def test_rejects_a_big_growth() -> None:
    with pytest.raises(ImplausibleSnapshot, match="grew from 12 to 30"):
        check(_watch(), _stored(12), _items(30), slug="demo")


def test_rejects_fewer_items_than_min_items() -> None:
    with pytest.raises(ImplausibleSnapshot, match="below min_items 4"):
        check(_watch(min_items=4), _stored(1), _items(3), slug="demo")


def test_overrides_disable_the_guards() -> None:
    check(_watch(min_items=1, max_drop_ratio=1.0), _stored(12), _items(1), slug="demo")
    check(_watch(max_growth_ratio=20.0), _stored(1), _items(12), slug="demo")


def test_small_count_changes_never_trip_the_ratio_guards() -> None:
    check(_watch(), _stored(1), _items(4), slug="demo")
    check(_watch(), _stored(4), _items(1), slug="demo")

    with pytest.raises(ImplausibleSnapshot, match="grew from 1 to 5"):
        check(_watch(), _stored(1), _items(5), slug="demo")
    with pytest.raises(ImplausibleSnapshot, match="dropped from 5 to 1"):
        check(_watch(), _stored(5), _items(1), slug="demo")


def test_message_names_the_escape_hatch() -> None:
    with pytest.raises(ImplausibleSnapshot) as excinfo:
        check(_watch(), _stored(12), _items(1), slug="pentling-aktuelles")

    message = str(excinfo.value)
    assert "max_drop_ratio" in message
    assert "state/pentling-aktuelles.json" in message
