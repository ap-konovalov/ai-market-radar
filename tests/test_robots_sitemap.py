"""Тесты robots.txt и sitemap: правила, приоритет, индекс, gzip, защита от бомб."""

import gzip

import pytest

from app.crawling.robots import RobotsPolicy, parse_robots
from app.crawling.sitemap import SitemapError, parse_sitemap

NS = 'xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"'


def urlset(*paths: str) -> bytes:
    """Собирает минимальный sitemap с указанными адресами."""
    items = "".join(f"<url><loc>{path}</loc></url>" for path in paths)
    return f'<?xml version="1.0"?><urlset {NS}>{items}</urlset>'.encode()


# --- robots.txt ---------------------------------------------------------------


def test_empty_robots_allows_everything() -> None:
    policy = parse_robots("")
    assert policy.allows("/catalog/item")


def test_disallow_for_other_agent_is_ignored() -> None:
    policy = parse_robots("User-agent: Googlebot\nDisallow: /\n")
    assert policy.allows("/catalog")


def test_disallow_for_our_agent_blocks() -> None:
    policy = parse_robots("User-agent: AI-Market-Radar\nDisallow: /admin\n")
    assert policy.allows("/catalog")
    assert not policy.allows("/admin/users")


def test_wildcard_group_applies_when_no_specific_group() -> None:
    policy = parse_robots("User-agent: *\nDisallow: /private\n")
    assert not policy.allows("/private/x")


def test_specific_group_wins_over_wildcard() -> None:
    """Если для нашего агента группа есть, правила '*' не применяются."""
    policy = parse_robots(
        "User-agent: *\nDisallow: /\n\nUser-agent: ai-market-radar\nDisallow: /admin\n"
    )
    assert policy.allows("/catalog")
    assert not policy.allows("/admin")


def test_longest_match_wins() -> None:
    policy = parse_robots(
        "User-agent: *\nDisallow: /catalog\nAllow: /catalog/divany\n"
    )
    assert not policy.allows("/catalog/stoly")
    assert policy.allows("/catalog/divany/uglovoy")


def test_allow_wins_on_equal_length() -> None:
    policy = parse_robots("User-agent: *\nDisallow: /catalog\nAllow: /catalog\n")
    assert policy.allows("/catalog")


def test_wildcard_and_end_anchor_in_pattern() -> None:
    policy = parse_robots("User-agent: *\nDisallow: /*.pdf$\n")
    assert not policy.allows("/docs/price.pdf")
    assert policy.allows("/docs/price.pdf.html")


def test_empty_disallow_means_allow_all() -> None:
    policy = parse_robots("User-agent: *\nDisallow:\n")
    assert policy.allows("/anything")


def test_percent_encoded_path_is_decoded_before_match() -> None:
    policy = parse_robots("User-agent: *\nDisallow: /каталог\n")
    assert not policy.allows("/%D0%BA%D0%B0%D1%82%D0%B0%D0%BB%D0%BE%D0%B3/x")


def test_two_user_agents_share_one_group() -> None:
    policy = parse_robots("User-agent: foo\nUser-agent: ai-market-radar\nDisallow: /x\n")
    assert not policy.allows("/x")


def test_sitemap_directives_are_collected() -> None:
    policy = parse_robots(
        "Sitemap: https://shop.example/sitemap.xml\n"
        "Sitemap: https://shop.example/news.xml\n"
        "User-agent: *\nDisallow: /admin\n"
    )
    assert policy.sitemaps == (
        "https://shop.example/sitemap.xml",
        "https://shop.example/news.xml",
    )


def test_comments_are_stripped() -> None:
    policy = parse_robots("# всё закрыто\nUser-agent: *\nDisallow: /  # кроме главной\n")
    assert not policy.allows("/catalog")


def test_unfetched_policy_allows_by_default() -> None:
    """Сеть не ответила — policy не блокирует, решение принимает вызывающий код."""
    policy = RobotsPolicy(fetched=False)
    assert policy.allows("/catalog")


# --- sitemap ------------------------------------------------------------------


def test_absolute_and_relative_locations() -> None:
    result = parse_sitemap(
        urlset("https://shop.example/a.html", "/b.html"),
        base_url="https://shop.example/sitemap.xml",
        max_urls=100,
    )
    assert result.urls == ("https://shop.example/a.html", "https://shop.example/b.html")


def test_sitemap_index_yields_children() -> None:
    body = (
        f'<?xml version="1.0"?><sitemapindex {NS}>'
        "<sitemap><loc>https://shop.example/one.xml</loc></sitemap>"
        "<sitemap><loc>https://shop.example/two.xml.gz</loc></sitemap>"
        "</sitemapindex>"
    ).encode()
    result = parse_sitemap(body, base_url="https://shop.example/sitemap.xml", max_urls=10)
    assert result.children == (
        "https://shop.example/one.xml",
        "https://shop.example/two.xml.gz",
    )
    assert result.urls == ()


def test_gzip_sitemap_is_decompressed() -> None:
    body = gzip.compress(urlset("https://shop.example/a.html"))
    result = parse_sitemap(body, base_url="https://shop.example/s.xml.gz", max_urls=10)
    assert result.urls == ("https://shop.example/a.html",)


def test_broken_xml_raises() -> None:
    with pytest.raises(SitemapError, match="разобрать XML"):
        parse_sitemap(b"<a>", base_url="https://shop.example/", max_urls=10)


def test_entity_expansion_bomb_is_blocked() -> None:
    """defusedxml не даёт развернуть сущности — иначе файл на килобайт съел бы память."""
    bomb = (
        '<?xml version="1.0"?>'
        '<!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;&lol;&lol;">]>'
        f'<urlset {NS}><url><loc>&lol2;</loc></url></urlset>'
    ).encode()
    with pytest.raises(SitemapError):
        parse_sitemap(bomb, base_url="https://shop.example/", max_urls=10)


def test_unknown_root_is_rejected() -> None:
    with pytest.raises(SitemapError, match="неизвестный корень"):
        parse_sitemap(b'<?xml version="1.0"?><rss></rss>', base_url="https://x/", max_urls=10)


def test_url_limit_is_enforced() -> None:
    with pytest.raises(SitemapError, match="лимит"):
        parse_sitemap(
            urlset(*[f"https://shop.example/{i}.html" for i in range(5)]),
            base_url="https://shop.example/sitemap.xml",
            max_urls=3,
        )


def test_duplicate_locations_are_collapsed() -> None:
    result = parse_sitemap(
        urlset("https://shop.example/a.html", "https://shop.example/a.html"),
        base_url="https://shop.example/sitemap.xml",
        max_urls=10,
    )
    assert result.urls == ("https://shop.example/a.html",)
