from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from xpath_checker.config import Site
from xpath_checker.diff import Change
from xpath_checker.extract import Item
from xpath_checker.feed import (
    MAX_ENTRIES,
    FeedError,
    entry_for_baseline,
    entry_for_change,
    load_entries,
    publish,
    read_channel,
)

SITE = Site(slug="demo", name="Demo", url="https://example.com/news", watches={})


def _entry(slug: str, item_id: str, published: datetime, watch: str = "main"):
    from xpath_checker.feed import entry_for_baseline

    item = Item(id=item_id, hash=f"hash-{item_id}", title=f"Title {item_id}", link=None)
    return entry_for_baseline(slug, watch, item, published)


def test_publish_writes_readable_feed(tmp_path: Path) -> None:
    path = tmp_path / "feeds" / "demo.xml"
    moment = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)

    publish(path, SITE, [_entry("demo", "a", moment)], generated_at=moment)

    entries = load_entries(path)
    assert [entry.title for entry in entries] == ["Title a"]
    assert entries[0].guid
    assert "2026" in path.read_text(encoding="utf-8")
    channel = read_channel(path)
    assert channel is not None
    assert (channel.title, channel.count) == ("Demo", 1)


def test_republishing_the_same_change_does_not_duplicate_entries(tmp_path: Path) -> None:
    path = tmp_path / "demo.xml"
    moment = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
    entry = _entry("demo", "a", moment)

    publish(path, SITE, [entry], generated_at=moment)
    publish(path, SITE, [entry], generated_at=moment)

    assert len(load_entries(path)) == 1


def test_feed_keeps_newest_entries_within_cap(tmp_path: Path) -> None:
    path = tmp_path / "demo.xml"
    moment = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
    entries = [
        _entry("demo", f"item-{index:03d}", moment + timedelta(minutes=index))
        for index in range(MAX_ENTRIES + 5)
    ]

    publish(path, SITE, entries, generated_at=moment)

    stored = load_entries(path)
    assert len(stored) == MAX_ENTRIES
    assert stored[0].title == f"Title item-{MAX_ENTRIES + 4:03d}"


def test_last_build_date_tracks_newest_entry(tmp_path: Path) -> None:
    path = tmp_path / "demo.xml"
    moment = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)

    publish(path, SITE, [], generated_at=moment)
    publish(path, SITE, [_entry("demo", "a", moment)], generated_at=moment)
    rendered = path.read_text(encoding="utf-8")

    assert "Fri, 02 Jan 2026 03:04:05 +0000" in rendered


def test_corrupt_feed_is_rejected_instead_of_silently_dropped(tmp_path: Path) -> None:
    path = tmp_path / "demo.xml"
    path.write_text("<rss><channel>", encoding="utf-8")

    with pytest.raises(FeedError, match="cannot read feed"):
        load_entries(path)


def test_entries_describe_the_item_and_its_previous_title(tmp_path: Path) -> None:
    path = tmp_path / "demo.xml"
    moment = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
    change = Change(
        watch="main",
        type="modified",
        item_id="a",
        title="Release moved to May",
        link=None,
        content_hash="h2",
        excerpt="Release moved to May. Pre-orders open now.",
        previous_title="Release in April",
    )
    german = replace(SITE, language="de")

    publish(path, german, [entry_for_change("demo", change, moment)], generated_at=moment)

    description = load_entries(path)[0].description
    assert description.startswith("modified in watch main")
    assert "Previously: Release in April" in description
    assert "Pre-orders open now." in description
    assert "<language>de</language>" in path.read_text(encoding="utf-8")


def test_control_characters_are_removed_so_the_feed_stays_readable(tmp_path: Path) -> None:
    path = tmp_path / "demo.xml"
    moment = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
    site = replace(SITE, name="Bad\x01Site")
    item = Item(
        id="a",
        hash="hash",
        title="Bad\x0btitle\x00",
        link="https://example.com/\x01x",
        excerpt="excerpt\x01",
    )
    entry = entry_for_baseline("demo", "main", item, moment)

    publish(path, site, [entry], generated_at=moment)

    rendered = path.read_text(encoding="utf-8")
    assert all(character not in rendered for character in "\x00\x01\x0b")
    stored = load_entries(path)
    assert stored[0].title == "Badtitle"
    assert stored[0].link == "https://example.com/x"
    channel = read_channel(path)
    assert channel is not None
    assert channel.title == "BadSite"


def test_publish_refuses_to_overwrite_a_non_rss_xml_file(tmp_path: Path) -> None:
    path = tmp_path / "demo.xml"
    original = "<data><item>not a feed</item></data>"
    path.write_text(original, encoding="utf-8")
    moment = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)

    with pytest.raises(FeedError, match="not an RSS document"):
        publish(path, SITE, [_entry("demo", "a", moment)], generated_at=moment)

    assert path.read_text(encoding="utf-8") == original


def test_recurring_identical_change_refreshes_the_same_entry(tmp_path: Path) -> None:
    path = tmp_path / "demo.xml"
    first = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
    second = datetime(2026, 1, 3, 3, 4, 5, tzinfo=UTC)
    change = Change(
        watch="main",
        type="modified",
        item_id="a",
        title="A",
        link=None,
        content_hash="h1",
    )

    publish(path, SITE, [entry_for_change("demo", change, first)], generated_at=first)
    publish(path, SITE, [entry_for_change("demo", change, second)], generated_at=second)

    stored = load_entries(path)
    assert len(stored) == 1
    assert stored[0].pub_date == second
