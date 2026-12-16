"""Turning fetched documents into trackable items."""

from __future__ import annotations

import copy
import hashlib
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from urllib.parse import urljoin

from lxml import etree
from lxml import html as lxml_html

from .config import Site, Watch

WHITESPACE_RE = re.compile(r"\s+")
FEED_DOCUMENT_RE = re.compile(
    r"^\s*(?:<\?xml[^>]*\?>\s*)?(?:<!--.*?-->\s*)*<\s*(?:rss|feed|rdf:RDF)\b",
    re.IGNORECASE | re.DOTALL,
)
XML_DECLARATION_RE = re.compile(r"^\s*<\?xml[^>]*\?>", re.IGNORECASE)
EXCERPT_CHARS = 280


class ExtractError(Exception):
    """Raised when a page cannot be parsed or a selector yields no usable items."""


@dataclass(frozen=True)
class Item:
    """One element matched by a watch, reduced to what we compare and publish."""

    id: str
    hash: str
    title: str
    link: str | None
    # Published in the feed only; kept out of the state so snapshots stay small.
    excerpt: str = field(default="", compare=False)

    def as_state(self) -> dict[str, str | None]:
        return {"hash": self.hash, "title": self.title, "link": self.link}


def normalize(value: str) -> str:
    return WHITESPACE_RE.sub(" ", unicodedata.normalize("NFC", value)).strip()


def parse_document(page: str) -> etree._Element:
    """Parse HTML, or a syndication feed when the document is RSS, Atom or RDF."""
    if FEED_DOCUMENT_RE.match(page):
        return _parse_feed(page)
    try:
        return lxml_html.document_fromstring(page)
    except (etree.ParserError, ValueError) as exc:
        raise ExtractError(f"cannot parse HTML: {exc}") from exc


def _parse_feed(page: str) -> etree._Element:
    # The declaration was already honoured while decoding, and lxml rejects a
    # str that still carries one, so drop it before encoding back to UTF-8.
    body = XML_DECLARATION_RE.sub("", page, count=1)
    parser = etree.XMLParser(recover=True, resolve_entities=False, no_network=True)
    try:
        root = etree.fromstring(body.encode("utf-8"), parser=parser)
    except (etree.XMLSyntaxError, ValueError) as exc:
        raise ExtractError(f"cannot parse feed: {exc}") from exc
    if root is None:
        raise ExtractError("cannot parse feed: empty document")
    return root


def extract_items(
    tree: etree._Element, watch: Watch, site: Site, *, page_url: str | None = None
) -> tuple[list[Item], list[str]]:
    """Return the watch's items plus warnings about ambiguous identities.

    `page_url` is the final URL after redirects; relative links resolve against it
    (or the document's `<base href>`), falling back to the configured site URL.
    """
    base_url = document_base(tree, page_url or site.url)
    nodes = _evaluate(tree, watch.xpath, where=f"watch '{watch.name}'")
    elements = [node for node in nodes if isinstance(node, etree._Element)]
    if len(elements) != len(nodes):
        raise ExtractError(
            f"watch '{watch.name}': selector {watch.xpath!r} must select elements, "
            "not attributes or text nodes"
        )
    if not elements:
        raise ExtractError(f"watch '{watch.name}': selector {watch.xpath!r} matched 0 elements")

    warnings: list[str] = []
    drafts: list[tuple[str | None, str, str, str | None, str]] = []
    for element in elements:
        content_hash, text = _content(element, watch)
        raw_id = (
            _first_string(element, watch.id_xpath, watch_name=watch.name, field="id_xpath")
            if watch.id_xpath
            else None
        )
        title = (
            _first_string(element, watch.title_xpath, watch_name=watch.name, field="title_xpath")
            if watch.title_xpath
            else ""
        )
        link = (
            _first_string(element, watch.link_xpath, watch_name=watch.name, field="link_xpath")
            if watch.link_xpath
            else None
        )
        if link:
            link = urljoin(base_url, link)
        drafts.append((raw_id, content_hash, title or raw_id or "", link, _excerpt(text)))

    if watch.id_xpath:
        missing_ids = sum(1 for raw_id, *_ in drafts if not raw_id)
        if missing_ids:
            warnings.append(
                f"watch '{watch.name}': id_xpath produced no value for {missing_ids} item(s); "
                "those items fall back to their content hash"
            )

    id_counts = Counter(raw_id for raw_id, *_ in drafts if raw_id)
    duplicates = {raw_id for raw_id, count in id_counts.items() if count > 1}
    for raw_id in sorted(duplicates):
        warnings.append(
            f"watch '{watch.name}': id {raw_id!r} appears {id_counts[raw_id]} times; "
            "those items fall back to their content hash"
        )

    items: list[Item] = []
    occurrences: Counter[str] = Counter()
    for raw_id, content_hash, title, link, excerpt in drafts:
        unique_id = raw_id if raw_id and raw_id not in duplicates else None
        base_id = unique_id or f"content:{content_hash[:16]}"
        occurrences[base_id] += 1
        count = occurrences[base_id]
        item_id = base_id if count == 1 else f"{base_id}#{count}"
        items.append(Item(id=item_id, hash=content_hash, title=title, link=link, excerpt=excerpt))

    for base_id, count in occurrences.items():
        if count > 1:
            warnings.append(
                f"watch '{watch.name}': {count} items share identical content ({base_id}); "
                "they are told apart by position, so reordering them may show as changes"
            )
    return items, warnings


def _content(element: etree._Element, watch: Watch) -> tuple[str, str]:
    """The item's content hash plus its normalized text (after `exclude_xpath`)."""
    content = _without_excluded(element, watch)
    text = normalize(" ".join(content.itertext()))
    parts: list[str] = []
    if "text" in watch.compare:
        parts.append(text)
    if "links" in watch.compare:
        parts.extend(normalize(href) for href in content.xpath("descendant-or-self::a/@href"))
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest(), text


def _excerpt(text: str) -> str:
    if len(text) <= EXCERPT_CHARS:
        return text
    return text[: EXCERPT_CHARS - 1].rstrip() + "…"


def document_base(tree: etree._Element, page_url: str) -> str:
    """The URL relative links resolve against: `<base href>` if present, else the page."""
    hrefs = tree.xpath("/html/head/base/@href")
    if hrefs and str(hrefs[0]).strip():
        return urljoin(page_url, str(hrefs[0]).strip())
    return page_url


def _without_excluded(element: etree._Element, watch: Watch) -> etree._Element:
    """A copy of the item without the subtrees named by `exclude_xpath`."""
    if not watch.exclude_xpath:
        return element
    content = copy.deepcopy(element)
    for expression in watch.exclude_xpath:
        nodes = _evaluate(content, expression, where=f"watch '{watch.name}': exclude_xpath")
        for node in nodes:
            if isinstance(node, etree._Element) and node is not content:
                parent = node.getparent()
                if parent is not None:
                    parent.remove(node)
    return content


def _evaluate(element: etree._Element, xpath: str, *, where: str) -> list:
    try:
        result = element.xpath(xpath)
    except etree.XPathError as exc:
        raise ExtractError(f"{where}: cannot evaluate XPath {xpath!r}: {exc}") from exc
    if not isinstance(result, list):
        raise ExtractError(f"{where}: XPath {xpath!r} must select nodes, not a scalar result")
    return result


def _first_string(
    element: etree._Element, xpath: str | None, *, watch_name: str, field: str
) -> str:
    if not xpath:
        return ""
    results = _evaluate(element, xpath, where=f"watch '{watch_name}': {field}")
    if not results:
        return ""
    value = results[0]
    if isinstance(value, str):
        text = value
    elif isinstance(value, etree._Element):
        text = " ".join(value.itertext())
    else:
        raise ExtractError(
            f"watch '{watch_name}': {field} {xpath!r} must select a node or string, "
            "not a scalar result"
        )
    return normalize(str(text))
