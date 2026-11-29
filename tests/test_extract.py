import pytest

from xpath_checker.config import Site, Watch
from xpath_checker.extract import ExtractError, extract_items, normalize, parse_document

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


def test_zero_matches_is_an_error() -> None:
    with pytest.raises(ExtractError, match="matched 0 elements"):
        _items("<html><body><p>nothing here</p></body></html>", _watch())


def test_attribute_selector_is_rejected() -> None:
    with pytest.raises(ExtractError, match="must select elements"):
        _items(LIST_PAGE, _watch(xpath="//article//@href"))
