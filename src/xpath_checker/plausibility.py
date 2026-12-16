"""Refusing snapshots that look like a broken selector instead of a real change."""

from __future__ import annotations

from .config import Watch
from .extract import Item


class ImplausibleSnapshot(Exception):
    """Raised when an item count is too far from the previous snapshot to be trusted."""


# Ratio guards ignore count changes up to this many items: on small lists a single
# added or removed entry is already a huge ratio, but never a sign of a broken selector.
RATIO_GRACE_ITEMS = 3


def check(watch: Watch, previous: dict[str, dict], current: list[Item], *, slug: str) -> None:
    """Raise when the current snapshot is implausible; report nothing otherwise."""
    found = len(current)
    if found < watch.min_items:
        hint = (
            f"fix the selector or delete state/{slug}.json to re-baseline"
            if previous
            else "fix the selector or lower 'min_items'"
        )
        raise ImplausibleSnapshot(
            f"watch '{watch.name}': {found} item(s) matched, below min_items {watch.min_items}; "
            f"{hint}"
        )

    before = len(previous)
    if before == 0 or abs(found - before) <= RATIO_GRACE_ITEMS:
        return

    dropped = (before - found) / before
    if dropped > watch.max_drop_ratio:
        raise ImplausibleSnapshot(
            f"watch '{watch.name}': item count dropped from {before} to {found} "
            f"({dropped:.0%}), above max_drop_ratio {watch.max_drop_ratio:g}; refusing to report. "
            f"Set 'max_drop_ratio: 1.0' for this watch or delete state/{slug}.json to re-baseline"
        )

    grown = (found - before) / before
    if grown > watch.max_growth_ratio:
        limit = watch.max_growth_ratio
        raise ImplausibleSnapshot(
            f"watch '{watch.name}': item count grew from {before} to {found} "
            f"({grown:.0%}), above max_growth_ratio {limit:g}; refusing to report. "
            f"Raise 'max_growth_ratio' for this watch or delete state/{slug}.json to re-baseline"
        )
