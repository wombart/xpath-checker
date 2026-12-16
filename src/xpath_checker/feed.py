"""Merging detected changes into the per-site RSS feed."""

from __future__ import annotations

import hashlib
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import format_datetime, parsedate_to_datetime
from pathlib import Path

from . import __version__
from .config import Site
from .diff import Change
from .extract import Item
from .fsutil import write_text_atomic

MAX_ENTRIES = 100
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
INVALID_XML_RE = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


class FeedError(Exception):
    """Raised when an existing feed cannot be read."""


@dataclass(frozen=True)
class FeedEntry:
    guid: str
    title: str
    link: str | None
    description: str
    watch: str
    pub_date: datetime


@dataclass(frozen=True)
class Channel:
    """Summary of an existing feed, used to render the index page."""

    title: str
    link: str
    count: int
    last_updated: datetime | None


def entry_for_change(slug: str, change: Change, published: datetime) -> FeedEntry:
    return _entry(
        slug,
        watch=change.watch,
        change_type=change.type,
        item_id=change.item_id,
        content_hash=change.content_hash,
        title=change.title,
        link=change.link,
        published=published,
        excerpt=change.excerpt,
        previous_title=change.previous_title,
    )


def entry_for_baseline(slug: str, watch: str, item: Item, published: datetime) -> FeedEntry:
    return _entry(
        slug,
        watch=watch,
        change_type="baseline",
        item_id=item.id,
        content_hash=item.hash,
        title=item.title or item.id,
        link=item.link,
        published=published,
        excerpt=item.excerpt,
    )


def publish(
    path: Path, site: Site, new_entries: list[FeedEntry], *, generated_at: datetime
) -> list[FeedEntry]:
    """Merge new entries into the existing feed, newest first, capped at MAX_ENTRIES."""
    existing = load_entries(path)
    merged = _dedupe([*new_entries, *existing])
    merged.sort(key=lambda entry: entry.pub_date, reverse=True)
    merged = merged[:MAX_ENTRIES]
    write_text_atomic(path, render(site, merged, generated_at=generated_at))
    return merged


def load_entries(path: Path) -> list[FeedEntry]:
    if not path.exists():
        return []
    try:
        root = ET.parse(path).getroot()
    except (ET.ParseError, OSError) as exc:
        raise FeedError(f"{path}: cannot read feed: {exc}") from exc
    if root.tag != "rss" or root.find("./channel") is None:
        raise FeedError(f"{path}: cannot read feed: not an RSS document")

    entries: list[FeedEntry] = []
    for node in root.findall("./channel/item"):
        guid = (node.findtext("guid") or "").strip()
        if not guid:
            continue
        entries.append(
            FeedEntry(
                guid=guid,
                title=node.findtext("title") or "",
                link=node.findtext("link") or None,
                description=node.findtext("description") or "",
                watch=node.findtext("category") or "",
                pub_date=_parse_date(node.findtext("pubDate")),
            )
        )
    return entries


def read_channel(path: Path) -> Channel | None:
    """Best-effort channel summary; returns None when the feed is unreadable."""
    try:
        root = ET.parse(path).getroot()
    except (ET.ParseError, OSError):
        return None
    channel = root.find("./channel")
    if channel is None:
        return None
    items = channel.findall("./item")
    dates = [_parse_date(node.findtext("pubDate")) for node in items]
    known = [date for date in dates if date > EPOCH]
    return Channel(
        title=channel.findtext("title") or path.stem,
        link=channel.findtext("link") or "",
        count=len(items),
        last_updated=max(known) if known else None,
    )


def render(site: Site, entries: list[FeedEntry], *, generated_at: datetime) -> str:
    rss = ET.Element("rss", {"version": "2.0"})
    channel = ET.SubElement(rss, "channel")
    ET.SubElement(channel, "title").text = _xml_safe(site.name)
    ET.SubElement(channel, "link").text = _xml_safe(site.url)
    ET.SubElement(channel, "description").text = _xml_safe(
        f"Changes detected on {site.name} by xpath-checker"
    )
    ET.SubElement(channel, "language").text = _xml_safe(site.language)
    ET.SubElement(channel, "lastBuildDate").text = _format_date(
        entries[0].pub_date if entries else generated_at
    )
    ET.SubElement(channel, "generator").text = f"xpath-checker {__version__}"

    for entry in entries:
        node = ET.SubElement(channel, "item")
        ET.SubElement(node, "title").text = _xml_safe(entry.title)
        if entry.link:
            ET.SubElement(node, "link").text = _xml_safe(entry.link)
        guid = ET.SubElement(node, "guid", {"isPermaLink": "false"})
        guid.text = _xml_safe(entry.guid)
        ET.SubElement(node, "pubDate").text = _format_date(entry.pub_date)
        ET.SubElement(node, "description").text = _xml_safe(entry.description)
        ET.SubElement(node, "category").text = _xml_safe(entry.watch)

    ET.indent(rss)
    body = ET.tostring(rss, encoding="unicode", xml_declaration=False)
    return '<?xml version="1.0" encoding="utf-8"?>\n' + body + "\n"


def _xml_safe(value: str) -> str:
    return INVALID_XML_RE.sub("", value)


def _entry(
    slug: str,
    *,
    watch: str,
    change_type: str,
    item_id: str,
    content_hash: str,
    title: str,
    link: str | None,
    published: datetime,
    excerpt: str = "",
    previous_title: str | None = None,
) -> FeedEntry:
    parts = [slug, watch, change_type, item_id, content_hash]
    guid = hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:32]
    description = f"{change_type} in watch {watch}"
    if previous_title:
        description += f"\nPreviously: {previous_title}"
    if excerpt:
        description += f"\n\n{excerpt}"
    return FeedEntry(
        guid=guid,
        title=title,
        link=link,
        description=description,
        watch=watch,
        pub_date=published,
    )


def _dedupe(entries: list[FeedEntry]) -> list[FeedEntry]:
    seen: set[str] = set()
    unique: list[FeedEntry] = []
    for entry in entries:
        if entry.guid in seen:
            continue
        seen.add(entry.guid)
        unique.append(entry)
    return unique


def _format_date(value: datetime) -> str:
    return format_datetime(value.astimezone(UTC))


def _parse_date(value: str | None) -> datetime:
    if not value:
        return EPOCH
    try:
        parsed = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return EPOCH
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)
