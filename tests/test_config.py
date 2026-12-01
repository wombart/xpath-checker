from pathlib import Path

import pytest

from xpath_checker.config import ConfigError, load_site, load_sites

VALID = """
url: https://example.com/news
watches:
  main:
    xpath: //article
    id_xpath: .//a/@href
"""


def _write(directory: Path, name: str, text: str) -> Path:
    path = directory / name
    path.write_text(text, encoding="utf-8")
    return path


def test_loads_site_with_defaults(tmp_path: Path) -> None:
    site = load_site(_write(tmp_path, "example.yml", VALID))

    assert site.slug == "example"
    assert site.name == "example"
    assert site.timeout == 30.0
    assert site.headers == {}
    watch = site.watches["main"]
    assert watch.compare == frozenset({"text"})
    assert watch.id_xpath == ".//a/@href"
    assert watch.ignore_removals is False
    assert watch.notify_removals is False


@pytest.mark.parametrize(("language", "valid"), [("de", True), ("de-DE", True), ("german", False)])
def test_language_must_be_a_language_tag(tmp_path: Path, language: str, valid: bool) -> None:
    path = _write(tmp_path, "demo.yml", f"language: {language}\n{VALID}")

    if valid:
        assert load_site(path).language == language
    else:
        with pytest.raises(ConfigError, match="'language'"):
            load_site(path)


def test_reads_all_optional_fields(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        "demo.yml",
        """
name: Demo
url: https://example.com/news
timeout: 5
headers:
  Accept-Language: de
watches:
  main:
    xpath: //article
    id_xpath: .//a/@href
    title_xpath: .//h2//text()
    link_xpath: .//a/@href
    exclude_xpath:
      - .//*[contains(@class,'timer')]
    compare: [text, links]
    ignore_removals: true
    notify_removals: false
    min_items: 3
    max_drop_ratio: 0.25
    max_growth_ratio: 2
""",
    )
    site = load_site(path)
    watch = site.watches["main"]

    assert site.name == "Demo"
    assert site.timeout == 5.0
    assert site.request_headers["Accept-Language"] == "de"
    assert watch.compare == frozenset({"text", "links"})
    assert watch.exclude_xpath == (".//*[contains(@class,'timer')]",)
    assert watch.ignore_removals is True
    assert watch.min_items == 3
    assert watch.max_drop_ratio == 0.25
    assert watch.max_growth_ratio == 2.0


@pytest.mark.parametrize(
    ("needle", "config"),
    [
        ("unknown key(s) ['extra']", VALID + "\nextra: 1\n"),
        ("'url' must be an absolute http(s) URL", VALID.replace("https://", "ftp://")),
        ("'watches' must be a non-empty mapping", "url: https://example.com\nwatches: {}\n"),
        ("invalid XPath", VALID.replace("//article", "//article[")),
        ("unknown compare mode(s)", VALID + "    compare: [html]\n"),
        ("must be true or false", VALID + "    ignore_removals: maybe\n"),
        ("unknown key(s) ['selctor']", VALID + "    selctor: //p\n"),
        ("invalid XPath", VALID + "    exclude_xpath: ['//a[' ]\n"),
        ("must be a string or a list", VALID + "    exclude_xpath:\n      nested: true\n"),
        ("'min_items' must be an integer >= 1", VALID + "    min_items: 0\n"),
        ("'max_drop_ratio' must be a number >= 0", VALID + "    max_drop_ratio: -0.5\n"),
        ("'max_growth_ratio' must be a number >= 0", VALID + "    max_growth_ratio: many\n"),
        ("watch name", VALID.replace("  main:", "  Main:")),
    ],
)
def test_rejects_invalid_configuration(tmp_path: Path, needle: str, config: str) -> None:
    path = _write(tmp_path, "example.yml", config)

    with pytest.raises(ConfigError) as excinfo:
        load_site(path)

    assert needle in str(excinfo.value)


def test_rejects_non_slug_file_name(tmp_path: Path) -> None:
    path = _write(tmp_path, "Example Site.yml", VALID)

    with pytest.raises(ConfigError, match="file name must be a slug"):
        load_site(path)


def test_load_sites_keeps_failures_separate(tmp_path: Path) -> None:
    _write(tmp_path, "good.yml", VALID)
    _write(tmp_path, "bad.yml", "url: not-a-url\nwatches:\n  main:\n    xpath: //a\n")

    sites, errors = load_sites(tmp_path)

    assert [site.slug for site in sites] == ["good"]
    assert [slug for slug, _error in errors] == ["bad"]
