"""Reading and writing committed snapshots."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .fsutil import write_text_atomic

STATE_VERSION = 1
STATUSES = frozenset({"ok", "error"})


class StateError(Exception):
    """Raised when a state file exists but cannot be used."""


@dataclass
class SiteState:
    """Everything remembered about one site between runs.

    Deliberately free of timestamps: an unchanged site must produce byte-identical
    state, otherwise every scheduled run would commit a no-op diff. For the same
    reason `consecutive_failures` is only written when a site enters the error
    state, so it is effectively 1 while failing and 0 otherwise.
    """

    slug: str
    status: str = "ok"
    consecutive_failures: int = 0
    watches: dict[str, dict[str, dict]] = field(default_factory=dict)

    def items(self, watch_name: str) -> dict[str, dict] | None:
        """Stored items for a watch, or None when this watch has no baseline yet."""
        value = self.watches.get(watch_name)
        return value if isinstance(value, dict) else None

    def to_json(self) -> str:
        payload = {
            "version": STATE_VERSION,
            "slug": self.slug,
            "status": self.status,
            "consecutive_failures": self.consecutive_failures,
            "watches": self.watches,
        }
        return json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def load_state(path: Path) -> SiteState | None:
    """Load a state file, or return None when the watch has never run."""
    if not path.exists():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise StateError(f"{path}: cannot read state: {exc}") from exc
    if not isinstance(raw, dict):
        raise StateError(f"{path}: expected a JSON object")

    version = raw.get("version")
    if isinstance(version, bool) or not isinstance(version, int) or version != STATE_VERSION:
        raise StateError(
            f"{path}: unsupported state version {version!r} (expected {STATE_VERSION})"
        )

    slug = raw.get("slug", path.stem)
    if not isinstance(slug, str) or not slug:
        raise StateError(f"{path}: 'slug' must be a non-empty string")

    status = raw.get("status", "ok")
    if not isinstance(status, str) or status not in STATUSES:
        raise StateError(f"{path}: 'status' must be one of {sorted(STATUSES)}")

    failures = raw.get("consecutive_failures", 0)
    if isinstance(failures, bool) or not isinstance(failures, int) or failures < 0:
        raise StateError(f"{path}: 'consecutive_failures' must be a non-negative integer")

    raw_watches = raw.get("watches", {})
    if not isinstance(raw_watches, dict):
        raise StateError(f"{path}: 'watches' must be an object")
    watches: dict[str, dict[str, dict]] = {}
    for name, items in raw_watches.items():
        if not isinstance(name, str) or not name:
            raise StateError(f"{path}: watch names must be non-empty strings")
        if not isinstance(items, dict):
            raise StateError(f"{path}: 'watches.{name}' must be an object")
        clean_items: dict[str, dict] = {}
        for item_id, stored in items.items():
            if not isinstance(item_id, str) or not item_id:
                raise StateError(f"{path}: item IDs in 'watches.{name}' must be non-empty strings")
            if not isinstance(stored, dict):
                raise StateError(f"{path}: 'watches.{name}.{item_id}' must be an object")
            item_hash = stored.get("hash")
            if not isinstance(item_hash, str) or not item_hash:
                raise StateError(
                    f"{path}: 'watches.{name}.{item_id}.hash' must be a non-empty string"
                )
            title = stored.get("title", "")
            if not isinstance(title, str):
                raise StateError(f"{path}: 'watches.{name}.{item_id}.title' must be a string")
            link = stored.get("link")
            if link is not None and not isinstance(link, str):
                raise StateError(
                    f"{path}: 'watches.{name}.{item_id}.link' must be a string or null"
                )
            clean_items[item_id] = {"hash": item_hash, "title": title, "link": link}
        watches[name] = clean_items

    return SiteState(
        slug=slug,
        status=status,
        consecutive_failures=failures,
        watches=watches,
    )


def save_state(path: Path, site_state: SiteState) -> None:
    write_text_atomic(path, site_state.to_json())
