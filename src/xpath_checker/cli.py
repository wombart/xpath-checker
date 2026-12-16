"""Command line interface."""

from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path

import click

from . import __version__, extract, fetch, notify
from .config import is_http_url, is_valid_slug, load_sites
from .run import run as run_checks

SITES_DIR = click.Path(file_okay=False, path_type=Path)
STATE_DIR = click.Path(file_okay=False, path_type=Path)
DOCS_DIR = click.Path(file_okay=False, path_type=Path)

CONFIG_TEMPLATE = """# xpath-checker site configuration.
# The file name ("{slug}") is this site's stable identity: it names the state file
# and the published feed (docs/feeds/{slug}.xml). Renaming the file resets history.
name: {title}
url: {url}

watches:
  # A watch tracks every element its XPath expression matches.
  main:
    xpath: //article
    # Relative to each matched element. Items are re-identified by this value, so it
    # must stay stable across runs (a link or an id attribute).
    id_xpath: .//a/@href
    # Optional: text used as the feed entry title.
    title_xpath: .//h2//text()
    # Optional: link used as the feed entry link.
    link_xpath: .//a/@href
    # What counts as item content. Add "links" to also compare hrefs of the item
    # itself and its descendants.
    compare: [text]
"""


@click.group()
@click.version_option(__version__, prog_name="xpath-checker")
def main() -> None:
    """Watch XPath-selected elements of web pages for changes."""


@main.command("run")
@click.option("--sites-dir", type=SITES_DIR, default=Path("sites"), show_default=True)
@click.option("--state-dir", type=STATE_DIR, default=Path("state"), show_default=True)
@click.option("--docs-dir", type=DOCS_DIR, default=Path("docs"), show_default=True)
@click.option("--site", "site_filter", multiple=True, help="Only check this site slug.")
@click.option("--dry-run", is_flag=True, help="Fetch and diff without writing files or notifying.")
@click.option("--no-notify", is_flag=True, help="Never send Pushover messages.")
@click.option(
    "--notification-file",
    type=click.Path(dir_okay=False, path_type=Path),
    default=None,
    help="Write the Pushover summary to this file instead of sending it (see notify-send).",
)
@click.option(
    "--fail-on",
    type=click.Choice(["new", "any"]),
    default="new",
    show_default=True,
    help="Exit 1 only for sites that start failing in this run, or for any failing site.",
)
def run_command(
    sites_dir: Path,
    state_dir: Path,
    docs_dir: Path,
    site_filter: tuple[str, ...],
    dry_run: bool,
    no_notify: bool,
    notification_file: Path | None,
    fail_on: str,
) -> None:
    """Check every configured site once."""
    code = run_checks(
        sites_dir=sites_dir,
        state_dir=state_dir,
        docs_dir=docs_dir,
        only=site_filter,
        dry_run=dry_run,
        notifications=not no_notify,
        notification_file=notification_file,
        fail_on="any" if fail_on == "any" else "new",
    )
    raise SystemExit(code)


@main.command("notify-send")
@click.argument("path", type=click.Path(dir_okay=False, path_type=Path))
def notify_send_command(path: Path) -> None:
    """Send a summary staged by `run --notification-file`, then delete it."""
    try:
        pending = notify.read_pending(path)
    except notify.NotifyError as exc:
        click.echo(f"error: {exc}", err=True)
        raise SystemExit(1) from exc
    if pending is None:
        click.echo("nothing to send")
        return
    title, message, url = pending
    if notify.notify_from_env(title, message, url):
        path.unlink(missing_ok=True)


@main.command("validate")
@click.option("--sites-dir", type=SITES_DIR, default=Path("sites"), show_default=True)
@click.option(
    "--fetch",
    "do_fetch",
    is_flag=True,
    help="Also fetch each page and report how many items every watch matches.",
)
def validate_command(sites_dir: Path, do_fetch: bool) -> None:
    """Validate site configuration files without changing any state."""
    if not sites_dir.is_dir():
        click.echo(f"error: sites directory '{sites_dir}' not found", err=True)
        raise SystemExit(2)

    sites, errors = load_sites(sites_dir)
    if not sites and not errors:
        click.echo(f"error: no site configuration found in '{sites_dir}'", err=True)
        raise SystemExit(2)

    failures = len(errors)
    for _slug, error in errors:
        click.echo(f"error: {error}", err=True)

    for site in sites:
        if not do_fetch:
            click.echo(f"ok: {site.slug} ({len(site.watches)} watch(es))")
            continue
        try:
            final_url, html_text = fetch.fetch_site(site)
            tree = extract.parse_document(html_text)
            for watch in site.watches.values():
                items, warnings = extract.extract_items(tree, watch, site, page_url=final_url)
                click.echo(f"ok: {site.slug}/{watch.name} matched {len(items)} item(s)")
                for warning in warnings:
                    click.echo(f"warning: {site.slug}: {warning}", err=True)
        except (fetch.FetchError, extract.ExtractError) as exc:
            click.echo(f"error: {site.slug}: {exc}", err=True)
            failures += 1
        except Exception as exc:
            click.echo(f"error: {site.slug}: unexpected {type(exc).__name__}: {exc}", err=True)
            failures += 1

    if failures:
        raise SystemExit(1)


@main.command("notify-test")
@click.option("--title", default="xpath-checker test", show_default=True)
@click.option("--message", default=None, help="Body text; defaults to a timestamped test message.")
@click.option("--url", default=None, help="Supplementary URL; defaults to FEED_INDEX_URL.")
def notify_test_command(title: str, message: str | None, url: str | None) -> None:
    """Send one Pushover message to verify credentials and connectivity."""
    token = os.environ.get("PUSHOVER_TOKEN", "").strip()
    user = os.environ.get("PUSHOVER_USER", "").strip()
    if not token or not user:
        click.echo("error: PUSHOVER_TOKEN and PUSHOVER_USER must be set", err=True)
        raise SystemExit(1)

    stamp = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")
    body = message or f"Test notification from xpath-checker at {stamp}"
    if url is not None and not notify.is_web_url(url):
        click.echo(f"error: --url {url!r} must be an absolute http(s) URL", err=True)
        raise SystemExit(1)
    try:
        notify.send(
            token=token,
            user=user,
            title=title,
            message=body,
            url=url or notify.pages_url_from_env(),
        )
    except notify.NotifyError as exc:
        click.echo(f"error: {exc}", err=True)
        raise SystemExit(1) from exc
    click.echo(f"sent Pushover message: {title}")


@main.command("init")
@click.argument("slug")
@click.option("--url", required=True, help="Absolute URL of the page to watch.")
@click.option("--sites-dir", type=SITES_DIR, default=Path("sites"), show_default=True)
@click.option("--force", is_flag=True, help="Overwrite an existing configuration file.")
def init_command(slug: str, url: str, sites_dir: Path, force: bool) -> None:
    """Write a starter configuration file for SLUG."""
    if not is_valid_slug(slug):
        raise SystemExit(
            f"error: slug {slug!r} must consist of lowercase letters, digits and dashes"
        )
    if not is_http_url(url):
        raise SystemExit(f"error: --url {url!r} must be an absolute http(s) URL")
    path = sites_dir / f"{slug}.yml"
    if path.exists() and not force:
        raise SystemExit(f"error: {path} already exists (use --force to overwrite)")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        CONFIG_TEMPLATE.format(slug=slug, title=slug.replace("-", " ").title(), url=url),
        encoding="utf-8",
    )
    click.echo(f"created {path}")


if __name__ == "__main__":
    main()
