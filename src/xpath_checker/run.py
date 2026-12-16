"""Orchestrating a complete check run."""

from __future__ import annotations

import sys
import time
import traceback
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from . import config, diff, extract, feed, fetch, index, notify, plausibility, state

POLITENESS_DELAY_SECONDS = 1.0

Sleep = Callable[[float], None]
Clock = Callable[[], float]
FailOn = Literal["new", "any"]
_UNSET = object()


@dataclass
class SiteResult:
    slug: str
    name: str
    status: str = "ok"
    error: str | None = None
    transition: str | None = None
    changes: list[diff.Change] = field(default_factory=list)
    reportable: list[diff.Change] = field(default_factory=list)
    seeded: int = 0

    def counts(self) -> dict[str, int]:
        counts = {"added": 0, "removed": 0, "modified": 0}
        for change in self.changes:
            counts[change.type] += 1
        return counts


def run(
    *,
    sites_dir: Path,
    state_dir: Path,
    docs_dir: Path,
    only: Iterable[str] = (),
    dry_run: bool = False,
    notifications: bool = True,
    notification_file: Path | None = None,
    fail_on: FailOn = "new",
    sleep: Sleep = time.sleep,
    clock: Clock = time.monotonic,
) -> int:
    """Check every configured site and return the process exit code.

    With `fail_on="new"` only sites that start failing in this run (or local write
    errors) make the exit code non-zero; `"any"` also counts sites that keep failing.
    """
    if not sites_dir.is_dir():
        print(f"error: sites directory '{sites_dir}' not found", file=sys.stderr)
        return 2

    sites, config_errors = config.load_sites(sites_dir)
    wanted = set(only)
    if wanted:
        sites = [site for site in sites if site.slug in wanted]
        config_errors = [item for item in config_errors if item[0] in wanted]
        known = {site.slug for site in sites} | {slug for slug, _error in config_errors}
        missing = sorted(wanted - known)
        if missing:
            print(f"error: unknown site slug(s): {', '.join(missing)}", file=sys.stderr)
            return 2
    if not sites and not config_errors:
        print(f"error: no site configuration found in '{sites_dir}'", file=sys.stderr)
        return 2

    now = datetime.now(UTC)
    results = [
        _record_failure(slug, slug, state_dir, str(error), dry_run=dry_run)
        for slug, error in config_errors
    ]

    last_request: dict[str, float] = {}
    for site in sites:
        host = (urlparse(site.url).hostname or "").lower()
        if host in last_request and not dry_run:
            wait = POLITENESS_DELAY_SECONDS - (clock() - last_request[host])
            if wait > 0:
                sleep(wait)
        try:
            results.append(
                _check_site(site, state_dir=state_dir, docs_dir=docs_dir, now=now, dry_run=dry_run)
            )
        except Exception as exc:  # one broken page must not stop the run
            traceback.print_exc()
            results.append(
                _record_failure(
                    site.slug,
                    site.name,
                    state_dir,
                    f"unexpected {type(exc).__name__}: {exc}",
                    dry_run=dry_run,
                )
            )
        last_request[host] = clock()

    run_failed = False
    if not dry_run:
        try:
            index.write(docs_dir)
        except OSError as exc:
            print(f"error: cannot write the index page: {exc}", file=sys.stderr)
            run_failed = True

    failures = 0
    for result in results:
        if result.status == "error" and (fail_on == "any" or result.transition == "failed"):
            failures += 1
        _print_result(result, dry_run=dry_run)

    if notifications:
        run_failed |= not _notify(results, dry_run=dry_run, notification_file=notification_file)

    return 1 if failures or run_failed else 0


def _check_site(
    site: config.Site, *, state_dir: Path, docs_dir: Path, now: datetime, dry_run: bool
) -> SiteResult:
    state_path = state_dir / f"{site.slug}.json"
    try:
        previous = state.load_state(state_path)
    except state.StateError as exc:
        return _record_failure(site.slug, site.name, state_dir, str(exc), dry_run=dry_run)

    try:
        final_url, html_text = fetch.fetch_site(site)
        tree = extract.parse_document(html_text)
        snapshots: dict[str, list[extract.Item]] = {}
        for watch in site.watches.values():
            items, warnings = extract.extract_items(tree, watch, site, page_url=final_url)
            for warning in warnings:
                print(f"warning: {site.slug}: {warning}", file=sys.stderr)
            snapshots[watch.name] = items
    except (fetch.FetchError, extract.ExtractError) as exc:
        return _record_failure(
            site.slug, site.name, state_dir, str(exc), dry_run=dry_run, previous=previous
        )

    plausibility_errors = _implausible(site, previous, snapshots)
    if plausibility_errors:
        return _record_failure(
            site.slug,
            site.name,
            state_dir,
            "; ".join(plausibility_errors),
            dry_run=dry_run,
            previous=previous,
        )

    result = SiteResult(slug=site.slug, name=site.name)
    entries: list[feed.FeedEntry] = []
    for watch in site.watches.values():
        stored = previous.items(watch.name) if previous is not None else None
        items = snapshots[watch.name]
        if stored is None:
            result.seeded += len(items)
            entries.extend(
                feed.entry_for_baseline(site.slug, watch.name, item, now) for item in items
            )
            continue
        changes = diff.diff_watch(watch, stored, items)
        result.changes.extend(changes)
        result.reportable.extend(change for change in changes if diff.is_reportable(watch, change))
        entries.extend(feed.entry_for_change(site.slug, change, now) for change in changes)

    recovered = previous is not None and previous.status == "error"

    fresh = state.SiteState(
        slug=site.slug,
        status="ok",
        consecutive_failures=0,
        watches={
            name: {item.id: item.as_state() for item in items} for name, items in snapshots.items()
        },
    )

    if dry_run:
        if recovered:
            result.transition = "recovered"
        return result

    # Feed first: entries carry deterministic GUIDs, so a retry after a state write
    # failure re-publishes the same entries instead of losing or duplicating them.
    try:
        feed.publish(docs_dir / "feeds" / f"{site.slug}.xml", site, entries, generated_at=now)
        state.save_state(state_path, fresh)
    except (feed.FeedError, OSError) as exc:
        print(f"error: {site.slug}: {exc}", file=sys.stderr)
        return _record_failure(
            site.slug, site.name, state_dir, str(exc), dry_run=dry_run, previous=previous
        )
    if recovered:
        result.transition = "recovered"
    return result


def _implausible(
    site: config.Site, previous: state.SiteState | None, snapshots: dict[str, list[extract.Item]]
) -> list[str]:
    """Collect guard violations for every watch; min_items also guards the baseline."""
    errors: list[str] = []
    for watch in site.watches.values():
        stored = previous.items(watch.name) if previous is not None else None
        try:
            plausibility.check(watch, stored or {}, snapshots[watch.name], slug=site.slug)
        except plausibility.ImplausibleSnapshot as exc:
            errors.append(str(exc))
    return errors


def _record_failure(
    slug: str,
    name: str,
    state_dir: Path,
    message: str,
    *,
    dry_run: bool,
    previous: state.SiteState | object | None = _UNSET,
) -> SiteResult:
    state_path = state_dir / f"{slug}.json"
    if previous is _UNSET:
        try:
            previous = state.load_state(state_path)
        except state.StateError as exc:
            # Never overwrite an unreadable state file: it may hold a fixable baseline
            # (e.g. merge conflict markers) that a fresh empty state would destroy.
            if str(exc) not in message:
                message = f"{message}; {exc}"
            return SiteResult(
                slug=slug, name=name, status="error", error=message, transition="failed"
            )

    loaded = previous if isinstance(previous, state.SiteState) else None
    transition = "failed" if loaded is None or loaded.status != "error" else None
    if transition and not dry_run and config.is_valid_slug(slug):
        current = state.SiteState(
            slug=loaded.slug if loaded is not None else slug,
            status="error",
            consecutive_failures=(loaded.consecutive_failures if loaded is not None else 0) + 1,
            watches=loaded.watches if loaded is not None else {},
        )
        try:
            state.save_state(state_path, current)
        except OSError as exc:
            print(f"error: {slug}: cannot write state: {exc}", file=sys.stderr)
            message = f"{message}; cannot write state: {exc}"

    return SiteResult(slug=slug, name=name, status="error", error=message, transition=transition)


def _print_result(result: SiteResult, *, dry_run: bool) -> None:
    prefix = "[dry-run] " if dry_run else ""
    if result.status == "error":
        print(f"{prefix}{result.slug}: FAILED - {result.error}", file=sys.stderr)
        return

    counts = result.counts()
    detail = ", ".join(f"{value} {kind}" for kind, value in counts.items() if value)
    if result.seeded:
        baseline = f"{result.seeded} item(s) seeded as baseline"
        detail = f"{detail}, {baseline}" if detail else baseline
    print(f"{prefix}{result.slug}: {detail or 'no changes'}")
    for change in result.changes:
        print(f"  {change.type[0].upper()} {change.watch}: {change.title}")


def _notify(
    results: list[SiteResult], *, dry_run: bool, notification_file: Path | None = None
) -> bool:
    """Send (or stage) the run summary; False only when staging it failed."""
    name_counts = Counter(result.name for result in results)
    labels = {
        result.slug: (
            result.name if name_counts[result.name] == 1 else f"{result.name} ({result.slug})"
        )
        for result in results
    }
    changes = [
        notify.SiteChange(site=labels[result.slug], watch=change.watch, change=change)
        for result in results
        for change in result.reportable
    ]
    errors = [
        f"{labels[result.slug]}: {result.error}"
        for result in results
        if result.status == "error" and result.transition == "failed"
    ]
    recoveries = [labels[result.slug] for result in results if result.transition == "recovered"]
    pages_url = notify.pages_url_from_env()

    composed = notify.compose(changes=changes, errors=errors, recoveries=recoveries)
    if composed is None:
        if notification_file is not None and not dry_run:
            notification_file.unlink(missing_ok=True)
        return True
    title, message = composed
    if dry_run:
        print(f"[dry-run] would send Pushover message '{title}':")
        print(message)
        return True
    if notification_file is not None:
        try:
            notify.write_pending(notification_file, title, message, pages_url)
        except OSError as exc:
            print(f"error: cannot write notification file: {exc}", file=sys.stderr)
            return False
        print(f"notice: staged Pushover summary in {notification_file}: {title}", file=sys.stderr)
        return True
    try:
        notify.notify_from_env(title, message, pages_url)
    except Exception as exc:  # notifications must never abort a finished run
        print(
            f"warning: Pushover notification failed: {type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
    return True
