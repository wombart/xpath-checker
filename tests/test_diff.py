from xpath_checker.config import Watch
from xpath_checker.diff import Change, diff_watch, is_reportable
from xpath_checker.extract import Item


def _watch(**overrides: object) -> Watch:
    defaults: dict[str, object] = {"name": "main", "xpath": "//article"}
    defaults.update(overrides)
    return Watch(**defaults)  # type: ignore[arg-type]


def _item(item_id: str, text: str, link: str | None = None) -> Item:
    return Item(id=item_id, hash=f"hash-{text}", title=text, link=link)


def _stored(*items: Item) -> dict[str, dict]:
    return {item.id: item.as_state() for item in items}


def test_detects_added_removed_and_modified() -> None:
    previous = _stored(_item("a", "A"), _item("b", "B"), _item("gone", "Gone"))
    current = [_item("a", "A changed"), _item("b", "B"), _item("new", "New")]

    changes = diff_watch(_watch(), previous, current)
    by_type: dict[str, list[str]] = {}
    for change in changes:
        by_type.setdefault(change.type, []).append(change.item_id)

    assert {kind: sorted(ids) for kind, ids in by_type.items()} == {
        "added": ["new"],
        "modified": ["a"],
        "removed": ["gone"],
    }


def test_reordering_alone_is_not_a_change() -> None:
    previous = _stored(_item("a", "A"), _item("b", "B"))

    assert diff_watch(_watch(), previous, [_item("b", "B"), _item("a", "A")]) == []


def test_modified_change_remembers_a_changed_title() -> None:
    previous = _stored(_item("a", "Old title"), _item("b", "B"))
    current = [_item("a", "New title"), Item(id="b", hash="other", title="B", link=None)]

    changes = {change.item_id: change for change in diff_watch(_watch(), previous, current)}

    assert changes["a"].previous_title == "Old title"
    assert changes["b"].previous_title is None


def test_ignore_removals_drops_removed_changes() -> None:
    previous = _stored(_item("a", "A"), _item("gone", "Gone"))

    changes = diff_watch(_watch(ignore_removals=True), previous, [_item("a", "A")])

    assert changes == []


def test_removals_are_not_reportable_by_default() -> None:
    watch = _watch()
    removed = Change(
        watch="main",
        type="removed",
        item_id="x",
        title="X",
        link=None,
        content_hash="hash",
    )
    added = Change(
        watch="main",
        type="added",
        item_id="y",
        title="Y",
        link=None,
        content_hash="hash",
    )

    assert is_reportable(watch, removed) is False
    assert is_reportable(watch, added) is True
    assert is_reportable(_watch(notify_removals=True), removed) is True
