"""Loading and validating per-site configuration files."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import yaml
from lxml import etree

from . import PROJECT_URL, __version__

DEFAULT_TIMEOUT = 30.0
DEFAULT_LANGUAGE = "en"
DEFAULT_COMPARE = ("text",)
DEFAULT_MIN_ITEMS = 1
DEFAULT_MAX_DROP_RATIO = 0.5
DEFAULT_MAX_GROWTH_RATIO = 1.0
COMPARE_MODES = frozenset({"text", "links"})

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
LANGUAGE_RE = re.compile(r"^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{1,8})*$")
ACCEPT = (
    "text/html,application/xhtml+xml,application/rss+xml,application/atom+xml,"
    "application/xml;q=0.9,*/*;q=0.8"
)

TOP_LEVEL_KEYS = frozenset({"name", "url", "timeout", "headers", "language", "watches"})
WATCH_KEYS = frozenset(
    {
        "xpath",
        "id_xpath",
        "title_xpath",
        "link_xpath",
        "exclude_xpath",
        "compare",
        "ignore_removals",
        "notify_removals",
        "min_items",
        "max_drop_ratio",
        "max_growth_ratio",
    }
)


class ConfigError(Exception):
    """Raised when a site configuration is missing or invalid."""


def is_valid_slug(value: object) -> bool:
    return isinstance(value, str) and SLUG_RE.fullmatch(value) is not None


def is_http_url(value: object) -> bool:
    if not isinstance(value, str) or any(character.isspace() for character in value):
        return False
    parsed = urlparse(value)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


@dataclass(frozen=True)
class Watch:
    """A single XPath expression whose matched elements are tracked as items."""

    name: str
    xpath: str
    id_xpath: str | None = None
    title_xpath: str | None = None
    link_xpath: str | None = None
    exclude_xpath: tuple[str, ...] = ()
    compare: frozenset[str] = field(default_factory=lambda: frozenset(DEFAULT_COMPARE))
    ignore_removals: bool = False
    notify_removals: bool = False
    min_items: int = DEFAULT_MIN_ITEMS
    max_drop_ratio: float = DEFAULT_MAX_DROP_RATIO
    max_growth_ratio: float = DEFAULT_MAX_GROWTH_RATIO


@dataclass(frozen=True)
class Site:
    """One monitored web page, identified by the slug derived from its file name."""

    slug: str
    name: str
    url: str
    watches: Mapping[str, Watch]
    timeout: float = DEFAULT_TIMEOUT
    headers: Mapping[str, str] = field(default_factory=dict)
    language: str = DEFAULT_LANGUAGE
    source: Path | None = None

    @property
    def request_headers(self) -> dict[str, str]:
        headers = {
            "User-Agent": f"xpath-checker/{__version__} (+{PROJECT_URL})",
            "Accept": ACCEPT,
        }
        for name, value in self.headers.items():
            for existing in [key for key in headers if key.lower() == name.lower()]:
                del headers[existing]
            headers[name] = value
        return headers

    @property
    def index_url(self) -> str:
        return self.url


def load_site(path: Path) -> Site:
    """Load and validate a single site configuration file."""
    slug = path.stem
    if not is_valid_slug(slug):
        raise ConfigError(
            f"{path.name}: file name must be a slug of lowercase letters, digits and dashes"
        )
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigError(f"{path.name}: invalid YAML: {exc}") from exc
    except OSError as exc:
        raise ConfigError(f"{path.name}: cannot read file: {exc}") from exc

    if not isinstance(raw, dict):
        raise ConfigError(f"{path.name}: expected a mapping at the top level")

    where = path.name
    _reject_unknown(raw, TOP_LEVEL_KEYS, where)

    url = raw.get("url")
    if not isinstance(url, str) or not is_http_url(url):
        raise ConfigError(f"{where}: 'url' must be an absolute http(s) URL")

    name = raw.get("name", slug)
    if not isinstance(name, str) or not name.strip():
        raise ConfigError(f"{where}: 'name' must be a non-empty string")

    timeout = raw.get("timeout", DEFAULT_TIMEOUT)
    if (
        isinstance(timeout, bool)
        or not isinstance(timeout, int | float)
        or not math.isfinite(timeout)
        or timeout <= 0
    ):
        raise ConfigError(f"{where}: 'timeout' must be a positive number of seconds")

    headers = raw.get("headers", {})
    if not isinstance(headers, dict):
        raise ConfigError(f"{where}: 'headers' must be a mapping of header names to values")
    for key, value in headers.items():
        if not isinstance(key, str) or not isinstance(value, str):
            raise ConfigError(f"{where}: header {key!r} must map a string to a string")
        if not key.strip() or any(char in key or char in value for char in "\r\n"):
            raise ConfigError(
                f"{where}: header {key!r} must have a non-empty name and single-line value"
            )

    language = raw.get("language", DEFAULT_LANGUAGE)
    if not isinstance(language, str) or not LANGUAGE_RE.fullmatch(language):
        raise ConfigError(f"{where}: 'language' must be a language tag such as 'en' or 'de-DE'")

    raw_watches = raw.get("watches")
    if not isinstance(raw_watches, dict) or not raw_watches:
        raise ConfigError(f"{where}: 'watches' must be a non-empty mapping")

    watches: dict[str, Watch] = {}
    for watch_name, spec in raw_watches.items():
        if not is_valid_slug(watch_name):
            raise ConfigError(
                f"{where}: watch name {watch_name!r} must be a slug of lowercase letters, "
                "digits and dashes"
            )
        watches[watch_name] = _parse_watch(watch_name, spec, f"{where}: watch '{watch_name}'")

    return Site(
        slug=slug,
        name=name,
        url=url,
        watches=watches,
        timeout=float(timeout),
        headers=dict(headers),
        language=language,
        source=path,
    )


def load_sites(sites_dir: Path) -> tuple[list[Site], list[tuple[str, ConfigError]]]:
    """Load every `*.yml` in `sites_dir`, keeping per-file failures separate."""
    sites: list[Site] = []
    errors: list[tuple[str, ConfigError]] = []
    for path in sorted(sites_dir.glob("*.yml")):
        try:
            sites.append(load_site(path))
        except ConfigError as exc:
            errors.append((path.stem, exc))
    return sites, errors


def _parse_watch(name: str, spec: Any, where: str) -> Watch:
    if not isinstance(spec, dict):
        raise ConfigError(f"{where}: expected a mapping")
    _reject_unknown(spec, WATCH_KEYS, where)

    xpath = _compile_xpath(spec.get("xpath"), f"{where}: 'xpath'")
    id_xpath = _optional_xpath(spec, "id_xpath", where)
    title_xpath = _optional_xpath(spec, "title_xpath", where)
    link_xpath = _optional_xpath(spec, "link_xpath", where)

    compare = spec.get("compare", list(DEFAULT_COMPARE))
    if isinstance(compare, str):
        compare = [compare]
    if not isinstance(compare, list) or not compare:
        raise ConfigError(f"{where}: 'compare' must be a non-empty list")
    if not all(isinstance(mode, str) for mode in compare):
        raise ConfigError(f"{where}: 'compare' must be a list of strings")
    unknown = sorted(set(compare) - COMPARE_MODES)
    if unknown:
        raise ConfigError(
            f"{where}: unknown compare mode(s) {unknown}; allowed: {sorted(COMPARE_MODES)}"
        )

    return Watch(
        name=name,
        xpath=xpath,
        id_xpath=id_xpath,
        title_xpath=title_xpath,
        link_xpath=link_xpath,
        exclude_xpath=_exclude_xpaths(spec, where),
        compare=frozenset(compare),
        ignore_removals=_flag(spec, "ignore_removals", where),
        notify_removals=_flag(spec, "notify_removals", where),
        min_items=_min_items(spec, where),
        max_drop_ratio=_ratio(spec, "max_drop_ratio", DEFAULT_MAX_DROP_RATIO, where),
        max_growth_ratio=_ratio(spec, "max_growth_ratio", DEFAULT_MAX_GROWTH_RATIO, where),
    )


def _compile_xpath(expr: Any, where: str) -> str:
    if not isinstance(expr, str) or not expr.strip():
        raise ConfigError(f"{where}: must be a non-empty XPath expression")
    try:
        etree.XPath(expr)
    except etree.XPathSyntaxError as exc:
        raise ConfigError(f"{where}: invalid XPath: {exc}") from exc
    return expr


def _optional_xpath(spec: Mapping[str, Any], key: str, where: str) -> str | None:
    if key not in spec:
        return None
    return _compile_xpath(spec[key], f"{where}: '{key}'")


def _exclude_xpaths(spec: Mapping[str, Any], where: str) -> tuple[str, ...]:
    raw = spec.get("exclude_xpath", [])
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list):
        raise ConfigError(f"{where}: 'exclude_xpath' must be a string or a list of strings")
    return tuple(_compile_xpath(expr, f"{where}: 'exclude_xpath'") for expr in raw)


def _flag(spec: Mapping[str, Any], key: str, where: str) -> bool:
    value = spec.get(key, False)
    if not isinstance(value, bool):
        raise ConfigError(f"{where}: '{key}' must be true or false")
    return value


def _min_items(spec: Mapping[str, Any], where: str) -> int:
    value = spec.get("min_items", DEFAULT_MIN_ITEMS)
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ConfigError(f"{where}: 'min_items' must be an integer >= 1")
    return value


def _ratio(spec: Mapping[str, Any], key: str, default: float, where: str) -> float:
    value = spec.get(key, default)
    if (
        isinstance(value, bool)
        or not isinstance(value, int | float)
        or not math.isfinite(value)
        or value < 0
    ):
        raise ConfigError(f"{where}: '{key}' must be a number >= 0")
    return float(value)


def _reject_unknown(mapping: Mapping[str, Any], allowed: frozenset[str], where: str) -> None:
    unknown = sorted(str(key) for key in mapping if key not in allowed)
    if unknown:
        raise ConfigError(f"{where}: unknown key(s) {unknown}; allowed: {sorted(allowed)}")
