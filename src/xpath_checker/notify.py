"""One Pushover summary message per run."""

from __future__ import annotations

import json
import os
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

import httpx

from .diff import Change
from .fsutil import write_text_atomic

PUSHOVER_URL = "https://api.pushover.net/1/messages.json"
MAX_MESSAGE_CHARS = 1024
MAX_TITLE_CHARS = 250
MAX_URL_CHARS = 512
MAX_ITEMS_PER_WATCH = 3
PAGES_URL_ENV = "FEED_INDEX_URL"
NOTIFY_RETRIES = 2
NOTIFY_BACKOFF_SECONDS = 1.0

MARKERS = {"added": "+", "removed": "-", "modified": "~"}

Sleep = Callable[[float], None]
# How many (changes, failed sites, recovered sites) a message line stands for.
Counts = tuple[int, int, int]


class NotifyError(Exception):
    """Raised when Pushover cannot be reached or rejects a message."""


@dataclass(frozen=True)
class SiteChange:
    site: str
    watch: str
    change: Change


def compose(
    *,
    changes: list[SiteChange],
    errors: list[str],
    recoveries: list[str],
) -> tuple[str, str] | None:
    """Build the title and message for this run, or None when there is nothing to say."""
    if not changes and not errors and not recoveries:
        return None

    counts = {"added": 0, "removed": 0, "modified": 0}
    for item in changes:
        counts[item.change.type] += 1

    headline: list[str] = []
    changed = [f"{value} {kind}" for kind, value in counts.items() if value]
    if changed:
        headline.append(", ".join(changed))
    if errors:
        headline.append(f"{len(errors)} site(s) failed")
    if recoveries:
        headline.append(f"{len(recoveries)} recovered")
    title = _clip("xpath-checker: " + " · ".join(headline), MAX_TITLE_CHARS)

    lines: list[tuple[str, Counts]] = [(f"! {_clip(error, 160)}", (0, 1, 0)) for error in errors]
    lines.extend((f"ok again: {_clip(site, 60)}", (0, 0, 1)) for site in recoveries)
    lines.extend(_change_lines(changes))

    kept: list[tuple[str, Counts]] = []
    used = 0
    for text, represented in lines:
        if used + len(text) + 1 > MAX_MESSAGE_CHARS:
            break
        kept.append((text, represented))
        used += len(text) + 1

    totals = (len(changes), len(errors), len(recoveries))
    omitted = _omitted(totals, kept)
    if any(omitted):
        footer = _footer(omitted)
        while kept and used + len(footer) + 1 > MAX_MESSAGE_CHARS:
            text, _represented = kept.pop()
            used -= len(text) + 1
            omitted = _omitted(totals, kept)
            footer = _footer(omitted)
        kept.append((footer, (0, 0, 0)))

    return title, "\n".join(text for text, _represented in kept)


def _omitted(totals: Counts, kept: list[tuple[str, Counts]]) -> Counts:
    shown = [sum(represented[i] for _text, represented in kept) for i in range(3)]
    return (totals[0] - shown[0], totals[1] - shown[1], totals[2] - shown[2])


def _footer(omitted: Counts) -> str:
    labels = ("change(s)", "failed site(s)", "recovered site(s)")
    parts = [
        f"+{count} more {label}" for count, label in zip(omitted, labels, strict=True) if count
    ]
    return "…" + ", ".join(parts)


def write_pending(path: Path, title: str, message: str, url: str | None) -> None:
    """Stage a summary so it can be sent after the snapshots were pushed."""
    payload = {"title": title, "message": message, "url": url}
    write_text_atomic(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def read_pending(path: Path) -> tuple[str, str, str | None] | None:
    """The staged summary, or None when there is nothing to send."""
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        title, message = str(payload["title"]), str(payload["message"])
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise NotifyError(f"{path}: cannot read staged notification: {exc}") from exc
    url = payload.get("url")
    return title, message, url if isinstance(url, str) and is_web_url(url) else None


def pages_url_from_env() -> str | None:
    """The Pages landing page to attach to messages, when configured."""
    value = os.environ.get(PAGES_URL_ENV, "").strip()
    if not value or not is_web_url(value):
        return None
    return value


def notify_from_env(title: str, message: str, url: str | None) -> bool:
    """Send via PUSHOVER_TOKEN/PUSHOVER_USER; report problems without failing the run."""
    token = os.environ.get("PUSHOVER_TOKEN", "").strip()
    user = os.environ.get("PUSHOVER_USER", "").strip()
    if not token or not user:
        print(
            "notice: PUSHOVER_TOKEN/PUSHOVER_USER not set - skipping Pushover notification",
            file=sys.stderr,
        )
        return False
    try:
        send(token=token, user=user, title=title, message=message, url=url)
    except NotifyError as exc:
        print(f"warning: Pushover notification failed: {exc}", file=sys.stderr)
        return False
    print(f"notice: sent Pushover summary: {title}", file=sys.stderr)
    return True


def send(
    *,
    token: str,
    user: str,
    title: str,
    message: str,
    url: str | None = None,
    sleep: Sleep = time.sleep,
) -> None:
    data = {"token": token, "user": user, "title": title, "message": message, "priority": "0"}
    if url and is_web_url(url) and len(url) <= MAX_URL_CHARS:
        data["url"] = url
        data["url_title"] = "Open feeds"

    last_error = "unknown error"
    for attempt in range(NOTIFY_RETRIES + 1):
        try:
            response = httpx.post(PUSHOVER_URL, data=data, timeout=30.0)
        except httpx.HTTPError as exc:
            last_error = f"cannot reach Pushover: {exc}"
        else:
            if response.status_code < 400:
                return
            last_error = (
                f"Pushover rejected the message (HTTP {response.status_code}): "
                f"{response.text[:200]}"
            )
            if response.status_code < 500 and response.status_code != 429:
                raise NotifyError(last_error)

        if attempt < NOTIFY_RETRIES:
            sleep(NOTIFY_BACKOFF_SECONDS * (2**attempt))

    raise NotifyError(last_error)


def _change_lines(changes: list[SiteChange]) -> list[tuple[str, Counts]]:
    grouped: dict[str, dict[str, list[Change]]] = {}
    for item in changes:
        grouped.setdefault(item.site, {}).setdefault(item.watch, []).append(item.change)

    lines: list[tuple[str, Counts]] = []
    for site, watches in grouped.items():
        lines.append((site, (0, 0, 0)))
        for watch, items in watches.items():
            counts = {"added": 0, "removed": 0, "modified": 0}
            for change in items:
                counts[change.type] += 1
            summary = ", ".join(f"{value} {kind}" for kind, value in counts.items() if value)
            lines.append((f"  {watch}: {summary}", (0, 0, 0)))
            for change in items[:MAX_ITEMS_PER_WATCH]:
                lines.append((f"    {MARKERS[change.type]} {_clip(change.title, 90)}", (1, 0, 0)))
            hidden = len(items) - MAX_ITEMS_PER_WATCH
            if hidden > 0:
                lines.append((f"    …and {hidden} more in {watch}", (hidden, 0, 0)))
    return lines


def is_web_url(value: str) -> bool:
    if not value or any(character.isspace() for character in value):
        return False
    parsed = urlparse(value)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def _clip(value: str, limit: int) -> str:
    text = " ".join(value.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"
