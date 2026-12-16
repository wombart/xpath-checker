import pytest

from xpath_checker.config import Site, Watch
from xpath_checker.extract import (
    EXCERPT_CHARS,
    ExtractError,
    extract_items,
    normalize,
    parse_document,
)

LIST_PAGE = """
<html><body>
<article><a href="/news/one"><h3>One</h3></a><p>First   item</p></article>
<article><a href="/news/two"><h3>Two</h3></a><p>Second item</p></article>
</body></html>
"""


def _site() -> Site:
    return Site(slug="demo", name="Demo", url="https://example.com/news", watches={})


def _watch(**overrides: object) -> Watch:
    defaults: dict[str, object] = {
        "name": "main",
        "xpath": "//article",
        "id_xpath": ".//h3/ancestor::a/@href",
        "title_xpath": ".//h3//text()",
        "link_xpath": ".//h3/ancestor::a/@href",
    }
    defaults.update(overrides)
    return Watch(**defaults)  # type: ignore[arg-type]


def _items(html: str, watch: Watch) -> list:
    items, _warnings = extract_items(parse_document(html), watch, _site())
    return items


def test_extracts_ids_titles_and_absolute_links() -> None:
    items = _items(LIST_PAGE, _watch())

    assert [item.id for item in items] == ["/news/one", "/news/two"]
    assert [item.title for item in items] == ["One", "Two"]
    assert items[0].link == "https://example.com/news/one"


def test_base_href_overrides_the_page_url_for_links() -> None:
    page = (
        '<html><head><base href="https://cdn.example.org/x/"></head><body>'
        '<article><a href="one"><h3>One</h3></a></article></body></html>'
    )

    items, _warnings = extract_items(
        parse_document(page), _watch(), _site(), page_url="https://example.com/moved"
    )

    assert items[0].link == "https://cdn.example.org/x/one"


def test_normalization_ignores_insignificant_whitespace() -> None:
    assert normalize("  First \n\t item ") == "First item"

    cramped = LIST_PAGE.replace("First   item", "First item")
    assert _items(cramped, _watch())[0].hash == _items(LIST_PAGE, _watch())[0].hash


def test_missing_id_xpath_falls_back_to_content_hash() -> None:
    items = _items(LIST_PAGE, _watch(id_xpath=None))

    assert all(item.id.startswith("content:") for item in items)
    assert items[0].id != items[1].id


def test_duplicate_ids_fall_back_to_content_hash_with_warning() -> None:
    duplicated = """
    <html><body>
    <article><a href="/news/one"><h3>One</h3></a></article>
    <article><a href="/news/one"><h3>One again</h3></a></article>
    </body></html>
    """
    items, warnings = extract_items(parse_document(duplicated), _watch(), _site())

    assert all(item.id.startswith("content:") for item in items)
    assert len(items) == 2
    assert any("appears 2 times" in warning for warning in warnings)


def test_identical_items_without_id_are_kept_apart_by_position() -> None:
    page = """
    <html><body>
    <article><h3>Sold out</h3></article>
    <article><h3>Sold out</h3></article>
    <article><h3>Sold out</h3></article>
    </body></html>
    """
    items, warnings = extract_items(parse_document(page), _watch(id_xpath=None), _site())

    first = items[0].id
    assert [item.id for item in items] == [first, f"{first}#2", f"{first}#3"]
    assert any("3 items share identical content" in warning for warning in warnings)


def test_items_carry_a_clipped_text_excerpt() -> None:
    page = "<html><body><article><h3>One</h3><p>" + "word " * 100 + "</p></article></body></html>"

    item = _items(page, _watch(id_xpath=None))[0]

    assert item.excerpt.startswith("One word word")
    assert len(item.excerpt) <= EXCERPT_CHARS
    assert item.excerpt.endswith("…")


def test_compare_links_detects_href_changes() -> None:
    changed = LIST_PAGE.replace('href="/news/one"', 'href="/news/one-moved"')
    text_only = _watch()
    with_links = _watch(compare=frozenset({"text", "links"}))

    assert _items(changed, text_only)[0].hash == _items(LIST_PAGE, text_only)[0].hash
    assert _items(changed, with_links)[0].hash != _items(LIST_PAGE, with_links)[0].hash


def test_exclude_xpath_ignores_volatile_subtrees() -> None:
    page = """
    <html><body>
    <article><h3>One</h3><span class="timer">00 : 00 : 01</span><p>Body</p></article>
    </body></html>
    """
    watch = _watch(exclude_xpath=(".//*[contains(@class,'timer')]",))

    assert (
        _items(page, watch)[0].hash
        == _items(page.replace("00 : 00 : 01", "12 : 34 : 56"), watch)[0].hash
    )
    assert (
        _items(page, watch)[0].hash != _items(page.replace("Body", "Body changed"), watch)[0].hash
    )


def test_exclude_xpath_also_hides_links_of_excluded_subtrees() -> None:
    page = """
    <html><body>
    <article><h3>One</h3><a class="promo" href="/promo/1">Promo</a><p>Body</p></article>
    </body></html>
    """
    watch = _watch(
        exclude_xpath=(".//*[contains(@class,'promo')]",),
        compare=frozenset({"text", "links"}),
    )
    changed = page.replace("/promo/1", "/promo/2")

    assert _items(page, watch)[0].hash == _items(changed, watch)[0].hash


FEED_PAGE = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/">
<channel>
  <title>Demo</title>
  <item>
    <title>One</title>
    <link>https://example.com/one</link>
    <guid isPermaLink="false">https://example.com/?p=1</guid>
    <pubDate>Mon, 30 Nov 2026 06:44:46 +0000</pubDate>
    <description><![CDATA[Short excerpt]]></description>
    <content:encoded><![CDATA[<p>Long body</p>]]></content:encoded>
  </item>
  <item>
    <title>Two</title>
    <link>https://example.com/two</link>
    <guid isPermaLink="false">https://example.com/?p=2</guid>
    <description><![CDATA[Second excerpt]]></description>
  </item>
</channel>
</rss>
"""


def _feed_watch(**overrides: object) -> Watch:
    defaults: dict[str, object] = {
        "name": "articles",
        "xpath": "//item",
        "id_xpath": "./guid",
        "title_xpath": "./title",
        "link_xpath": "./link",
    }
    defaults.update(overrides)
    return Watch(**defaults)  # type: ignore[arg-type]


def test_parses_rss_feeds_including_void_link_elements() -> None:
    items = _items(FEED_PAGE, _feed_watch())

    assert [item.id for item in items] == ["https://example.com/?p=1", "https://example.com/?p=2"]
    assert [item.title for item in items] == ["One", "Two"]
    assert items[0].link == "https://example.com/one"


def test_feed_content_encoded_can_be_excluded() -> None:
    watch = _feed_watch(exclude_xpath=("./*[local-name()='encoded']",))
    edited_body = FEED_PAGE.replace("Long body", "Changed body")

    assert _items(FEED_PAGE, watch)[0].hash == _items(edited_body, watch)[0].hash
    assert _items(FEED_PAGE, _feed_watch())[0].hash != _items(edited_body, _feed_watch())[0].hash


def test_zero_matches_is_an_error() -> None:
    with pytest.raises(ExtractError, match="matched 0 elements"):
        _items("<html><body><p>nothing here</p></body></html>", _watch())


def test_attribute_selector_is_rejected() -> None:
    with pytest.raises(ExtractError, match="must select elements"):
        _items(LIST_PAGE, _watch(xpath="//article//@href"))


def test_scalar_xpath_is_rejected_as_extract_error() -> None:
    with pytest.raises(ExtractError, match="scalar result"):
        _items(LIST_PAGE, _watch(xpath="count(//article)"))


def test_scalar_item_value_xpath_is_rejected_as_extract_error() -> None:
    with pytest.raises(ExtractError, match="scalar result"):
        _items(LIST_PAGE, _watch(id_xpath="count(.//a)"))


def test_undefined_namespace_prefix_is_an_extract_error() -> None:
    with pytest.raises(ExtractError, match="cannot evaluate XPath"):
        _items(LIST_PAGE, _watch(xpath="//x:article"))


def test_missing_id_values_are_warned_about() -> None:
    page = """
    <html><body>
    <article><h3>No link</h3></article>
    <article><a href="/news/two"><h3>Two</h3></a></article>
    </body></html>
    """
    items, warnings = extract_items(parse_document(page), _watch(), _site())

    assert items[0].id.startswith("content:")
    assert any("id_xpath produced no value for 1 item(s)" in warning for warning in warnings)


def test_compare_links_includes_the_item_itself_when_it_is_an_anchor() -> None:
    page = '<html><body><a href="/one">One</a></body></html>'
    watch = Watch(
        name="links",
        xpath="//a",
        id_xpath="./@href",
        title_xpath="./text()",
        link_xpath="./@href",
    )
    with_links = Watch(
        name="links",
        xpath="//a",
        id_xpath="./@href",
        title_xpath="./text()",
        link_xpath="./@href",
        compare=frozenset({"text", "links"}),
    )

    changed = page.replace("/one", "/two")

    assert _items(page, watch)[0].hash == _items(changed, watch)[0].hash
    assert _items(page, with_links)[0].hash != _items(changed, with_links)[0].hash
