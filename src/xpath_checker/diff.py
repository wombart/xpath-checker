"""Comparing two snapshots of a watch into changes."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from .config import Watch
from .extract import Item

ChangeType = Literal["added", "removed", "modified"]


@dataclass(frozen=True)
class Change:
    """A single difference between two snapshots, addressed by watch and item id."""

    watch: str
    type: ChangeType
    item_id: str
    title: str
    link: str | None
    content_hash: str
    excerpt: str = ""
    previous_title: str | None = None


def diff_watch(watch: Watch, previous: dict[str, dict], current: list[Item]) -> list[Change]:
    """Compare a stored snapshot with fresh items; order alone is never a change."""
    changes: list[Change] = []
    current_by_id = {item.id: item for item in current}

    for item in current:
        stored = previous.get(item.id)
        if stored is None:
            changes.append(_from_item(watch, "added", item))
        elif stored.get("hash") != item.hash:
            old_title = str(stored.get("title") or "")
            renamed = old_title if old_title and old_title != (item.title or item.id) else None
            changes.append(_from_item(watch, "modified", item, previous_title=renamed))

    if not watch.ignore_removals:
        for item_id in sorted(previous):
            if item_id in current_by_id:
                continue
            stored = previous[item_id]
            changes.append(
                Change(
                    watch=watch.name,
                    type="removed",
                    item_id=item_id,
                    title=str(stored.get("title") or item_id),
                    link=stored.get("link") or None,
                    content_hash=str(stored.get("hash") or ""),
                )
            )
    return changes


def is_reportable(watch: Watch, change: Change) -> bool:
    """Whether a change deserves a push notification."""
    if change.type == "removed":
        return watch.notify_removals and not watch.ignore_removals
    return True


def _from_item(
    watch: Watch, change_type: ChangeType, item: Item, *, previous_title: str | None = None
) -> Change:
    return Change(
        watch=watch.name,
        type=change_type,
        item_id=item.id,
        title=item.title or item.id,
        link=item.link,
        content_hash=item.hash,
        excerpt=item.excerpt,
        previous_title=previous_title,
    )
