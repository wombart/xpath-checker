from datetime import UTC, datetime
from pathlib import Path

from xpath_checker import feed, index
from xpath_checker.config import Site
from xpath_checker.extract import Item

MOMENT = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)


def _publish(docs_dir: Path, slug: str, name: str, item_title: str) -> None:
    site = Site(slug=slug, name=name, url="https://example.com/news", watches={})
    item = Item(id="a", hash="hash", title=item_title, link=None)
    entry = feed.entry_for_baseline(slug, "main", item, MOMENT)
    feed.publish(docs_dir / "feeds" / f"{slug}.xml", site, [entry], generated_at=MOMENT)


def test_lists_every_feed(tmp_path: Path) -> None:
    _publish(tmp_path, "alpha", "Alpha News", "First")
    _publish(tmp_path, "beta", "Beta News", "Second")

    html = index.build(tmp_path)

    assert 'href="feeds/alpha.xml"' in html
    assert 'href="feeds/beta.xml"' in html
    assert "Alpha News" in html
    assert "1 entry" in html


def test_escapes_markup_from_configuration(tmp_path: Path) -> None:
    _publish(tmp_path, "evil", "<script>alert(1)</script>", "<b>bold</b>")

    html = index.build(tmp_path)

    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "<b>bold</b>" not in html


def test_explains_an_empty_docs_directory(tmp_path: Path) -> None:
    assert "No feeds yet" in index.build(tmp_path)


def test_write_creates_the_index_file(tmp_path: Path) -> None:
    index.write(tmp_path)

    assert (tmp_path / "index.html").read_text(encoding="utf-8").startswith("<!doctype html>")
