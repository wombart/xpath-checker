"""Rendering the GitHub Pages landing page that lists all feeds."""

from __future__ import annotations

from html import escape
from pathlib import Path

from .feed import Channel, read_channel
from .fsutil import write_text_atomic

INDEX_NAME = "index.html"


def build(docs_dir: Path) -> str:
    feeds_dir = docs_dir / "feeds"
    rows: list[str] = []
    for path in sorted(feeds_dir.glob("*.xml")):
        channel = read_channel(path)
        if channel is None:
            continue
        rows.append(_row(path.name, channel))

    if rows:
        body = "\n".join(rows)
    else:
        body = '<p class="empty">No feeds yet. The first scheduled run creates them.</p>'

    return _TEMPLATE.format(rows=body)


def write(docs_dir: Path) -> None:
    write_text_atomic(docs_dir / INDEX_NAME, build(docs_dir))


def _row(file_name: str, channel: Channel) -> str:
    href = escape(f"feeds/{file_name}", quote=True)
    title = escape(channel.title or file_name)
    updated = (
        channel.last_updated.strftime("%Y-%m-%d %H:%M UTC")
        if channel.last_updated is not None
        else "no entries yet"
    )
    entries = f"{channel.count} entr{'y' if channel.count == 1 else 'ies'}"
    site = ""
    if channel.link:
        site = (
            f'<a class="site" href="{escape(channel.link, quote=True)}"'
            f' rel="noopener">{escape(channel.link)}</a>'
        )
    return (
        '<article class="feed">\n'
        f'  <h2><a href="{href}">{title}</a></h2>\n'
        f"  <p>{entries} &middot; last change {escape(updated)}</p>\n"
        f"  {site}\n"
        "</article>"
    )


_TEMPLATE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>xpath-checker feeds</title>
<style>
  :root {{ color-scheme: light dark; }}
  body {{
    margin: 0 auto; padding: 2.5rem 1.25rem; max-width: 46rem;
    font: 16px/1.55 system-ui, -apple-system, "Segoe UI", sans-serif;
  }}
  h1 {{ margin: 0 0 .25rem; font-size: 1.6rem; }}
  .meta {{ margin: 0 0 2rem; opacity: .65; font-size: .85rem; }}
  .feed {{ border-top: 1px solid rgba(128,128,128,.35); padding: 1rem 0; }}
  .feed h2 {{ margin: 0 0 .35rem; font-size: 1.15rem; }}
  .feed p {{ margin: 0; font-size: .9rem; opacity: .8; }}
  .feed .site {{ font-size: .8rem; word-break: break-all; }}
  .empty {{ opacity: .7; }}
</style>
</head>
<body>
<h1>xpath-checker feeds</h1>
<p class="meta">RSS feeds of detected page changes</p>
{rows}
</body>
</html>
"""
