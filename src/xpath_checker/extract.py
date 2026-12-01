"""Turning fetched documents into trackable items."""

from __future__ import annotations

import copy
import hashlib
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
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


class ExtractError(Exception):
    """Raised when a page cannot be parsed or a selector yields no usable items."""


@dataclass(frozen=True)
class Item:
    """One element matched by a watch, reduced to what we compare and publish."""

    id: str
    hash: str
    title: str
    link: str | None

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
    nodes = tree.xpath(watch.xpath)
    elements = [node for node in nodes if isinstance(node, etree._Element)]
    if len(elements) != len(nodes):
        raise ExtractError(
            f"watch '{watch.name}': selector {watch.xpath!r} must select elements, "
            "not attributes or text nodes"
        )
    if not elements:
        raise ExtractError(f"watch '{watch.name}': selector {watch.xpath!r} matched 0 elements")

    warnings: list[str] = []
    drafts: list[tuple[str | None, str, str, str | None]] = []
    for element in elements:
        content_hash = _content_hash(element, watch)
        raw_id = _first_string(element, watch.id_xpath) if watch.id_xpath else None
        title = _first_string(element, watch.title_xpath) if watch.title_xpath else ""
        link = _first_string(element, watch.link_xpath) if watch.link_xpath else None
        if link:
            link = urljoin(base_url, link)
        drafts.append((raw_id, content_hash, title or raw_id or "", link))

    id_counts = Counter(raw_id for raw_id, *_ in drafts if raw_id)
    duplicates = {raw_id for raw_id, count in id_counts.items() if count > 1}
    for raw_id in sorted(duplicates):
        warnings.append(
            f"watch '{watch.name}': id {raw_id!r} appears {id_counts[raw_id]} times; "
            "those items fall back to their content hash"
        )

    items: list[Item] = []
    seen: set[str] = set()
    for raw_id, content_hash, title, link in drafts:
        if raw_id and raw_id in duplicates:
            item_id = f"content:{content_hash[:16]}"
        else:
            item_id = raw_id or f"content:{content_hash[:16]}"
        if item_id in seen:
            continue
        seen.add(item_id)
        items.append(Item(id=item_id, hash=content_hash, title=title, link=link))
    return items, warnings


def document_base(tree: etree._Element, page_url: str) -> str:
    """The URL relative links resolve against: `<base href>` if present, else the page."""
    hrefs = tree.xpath("/html/head/base/@href")
    if hrefs and str(hrefs[0]).strip():
        return urljoin(page_url, str(hrefs[0]).strip())
    return page_url


def _content_hash(element: etree._Element, watch: Watch) -> str:
    content = _without_excluded(element, watch)
    parts: list[str] = []
    if "text" in watch.compare:
        parts.append(normalize(" ".join(content.itertext())))
    if "links" in watch.compare:
        parts.extend(normalize(href) for href in content.xpath(".//a/@href"))
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()


def _without_excluded(element: etree._Element, watch: Watch) -> etree._Element:
    """A copy of the item without the subtrees named by `exclude_xpath`."""
    if not watch.exclude_xpath:
        return element
    content = copy.deepcopy(element)
    for expression in watch.exclude_xpath:
        for node in content.xpath(expression):
            if isinstance(node, etree._Element) and node is not content:
                parent = node.getparent()
                if parent is not None:
                    parent.remove(node)
    return content


def _first_string(element: etree._Element, xpath: str | None) -> str:
    if not xpath:
        return ""
    results = element.xpath(xpath)
    if not results:
        return ""
    value = results[0]
    text = value if isinstance(value, str) else " ".join(value.itertext())
    return normalize(str(text))
