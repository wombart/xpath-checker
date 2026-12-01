"""Reading and writing committed snapshots."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .fsutil import write_text_atomic

STATE_VERSION = 1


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
    if version != STATE_VERSION:
        raise StateError(
            f"{path}: unsupported state version {version!r} (expected {STATE_VERSION})"
        )

    raw_watches = raw.get("watches", {})
    if not isinstance(raw_watches, dict):
        raise StateError(f"{path}: 'watches' must be an object")
    watches: dict[str, dict[str, dict]] = {}
    for name, items in raw_watches.items():
        if not isinstance(items, dict):
            raise StateError(f"{path}: 'watches.{name}' must be an object")
        watches[str(name)] = {
            str(item_id): stored for item_id, stored in items.items() if isinstance(stored, dict)
        }

    try:
        failures = int(raw.get("consecutive_failures") or 0)
    except (TypeError, ValueError) as exc:
        raise StateError(f"{path}: 'consecutive_failures' must be a number") from exc

    return SiteState(
        slug=str(raw.get("slug") or path.stem),
        status=str(raw.get("status") or "ok"),
        consecutive_failures=failures,
        watches=watches,
    )


def save_state(path: Path, site_state: SiteState) -> None:
    write_text_atomic(path, site_state.to_json())
