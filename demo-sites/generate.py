"""Создаёт демонстрационные сайты из списка товаров."""

import argparse
import gzip
import json
from html import escape
from pathlib import Path
from urllib.parse import urlsplit

SCHEMA_AVAILABILITY = {
    "in_stock": "https://schema.org/InStock",
    "out_of_stock": "https://schema.org/OutOfStock",
    "preorder": "https://schema.org/PreOrder",
    "made_to_order": "https://schema.org/MadeToOrder",
}

OG_AVAILABILITY = {
    "in_stock": "instock",
    "out_of_stock": "outofstock",
    "preorder": "preorder",
    "made_to_order": "made to order",
}

PAGE = """<!DOCTYPE html>
<html lang="ru">
<head>
  <meta charset="utf-8">
  <title>{title}</title>
{head}
</head>
<body>
  <header><a href="../index.html">{site_name}</a></header>
  <nav><a href="index.html">Каталог</a></nav>
  <main>
{body}
  </main>
</body>
</html>
"""

JSON_LD_HEAD = '  <script type="application/ld+json">{json_ld}</script>'

MICRODATA_BODY = """    <div itemscope itemtype="https://schema.org/Product">
      <h1 itemprop="name">{title}</h1>
      <span itemprop="brand" itemscope itemtype="https://schema.org/Brand">
        <span itemprop="name">{brand}</span>
      </span>
      <div itemprop="offers" itemscope itemtype="https://schema.org/Offer">
        <meta itemprop="price" content="{price}">
        <meta itemprop="priceCurrency" content="RUB">
        <link itemprop="availability" href="{availability}">
        <p class="price">{price} ₽</p>
      </div>
      <p class="production-time">Срок изготовления: {days} дн.</p>
{config_props}
{reviews_md}
    </div>"""

HTML_BODY = """    <h1>{title}</h1>
    <p class="price">{price} ₽</p>
    <p class="brand">Бренд: {brand}</p>
    <p class="production-time">Срок изготовления: {days} дн.</p>"""

HTML_ONLY_HEAD = """  <meta property="og:type" content="product">
  <meta property="og:title" content="{title}">
  <meta property="product:price:amount" content="{price}">
  <meta property="product:price:currency" content="RUB">
  <meta property="product:brand" content="{brand}">
  <meta property="og:availability" content="{availability_word}">
{config_meta}"""

CONFIG_PROPERTY_LABELS = {
    "product_type": "Тип изделия",
    "format": "Формат",
    "cover_material": "Материал",
    "volume_pages": "Объём, стр.",
    "personalization": "Персонализация",
}


def _config_json_ld(product: dict) -> list[dict]:
    """Добавляет характеристики товара в структурированные сведения страницы."""
    config = product.get("config") or {}
    return [
        {
            "@type": "PropertyValue",
            "name": CONFIG_PROPERTY_LABELS[key],
            "value": config[key],
        }
        for key in CONFIG_PROPERTY_LABELS
        if key in config
    ]


def _config_microdata(product: dict) -> str:
    """Добавляет характеристики товара в микроразметку страницы."""
    config = product.get("config") or {}
    blocks = []
    for key in CONFIG_PROPERTY_LABELS:
        if key not in config:
            continue
        blocks.append(
            '      <div itemprop="additionalProperty" itemscope '
            'itemtype="https://schema.org/PropertyValue">\n'
            f'        <meta itemprop="name" content="{CONFIG_PROPERTY_LABELS[key]}">\n'
            f'        <meta itemprop="value" content="{config[key]}">\n'
            '      </div>'
        )
    return "\n".join(blocks)


def _config_meta(product: dict) -> str:
    """Добавляет характеристики товара в метатеги страницы."""
    config = product.get("config") or {}
    meta_key = {
        "product_type": "product:type",
        "format": "product:format",
        "cover_material": "product:material",
        "volume_pages": "product:volume",
        "personalization": "product:personalization",
    }
    return "\n".join(
        f'  <meta property="{meta_key[key]}" content="{config[key]}">'
        for key in CONFIG_PROPERTY_LABELS
        if key in config
    )


def reviews_for(reviews_index: dict, site_slug: str, product_slug: str) -> list[dict]:
    """Отзывы одной карточки: корпус один на все сайты, ключ — (сайт, товар)."""
    return reviews_index.get((site_slug, product_slug), [])


def _review_meta(reviews: list[dict]) -> dict:
    """Сводка оценок для AggregateRating: без отзывов разметки нет."""
    if not reviews:
        return {}
    ratings = [review["rating"] for review in reviews]
    return {
        "ratingValue": round(sum(ratings) / len(ratings), 2),
        "reviewCount": len(ratings),
    }


def _reviews_json_ld(reviews: list[dict], page_url: str) -> list[dict]:
    """Добавляет отзывы в структурированные данные страницы."""
    nodes: list[dict] = []
    for review in reviews:
        nodes.append(
            {
                "@type": "Review",
                "reviewBody": review["text"],
                "datePublished": review["review_date"],
                "author": {"@type": "Organization", "name": "Синтетический корпус демо-сайта"},
                "reviewRating": {
                    "@type": "Rating",
                    "ratingValue": review["rating"],
                    "bestRating": 5,
                    "worstRating": 1,
                },
                "identifier": review["review_id"],
                "url": f"{page_url}#review-{review['review_id']}",
            }
        )
    return nodes


def _reviews_microdata(reviews: list[dict]) -> str:
    """Добавляет отзывы в микроразметку страницы."""
    blocks: list[str] = []
    for review in reviews:
        blocks.append(
            '      <div itemprop="review" itemscope itemtype="https://schema.org/Review"'
            f' id="review-{review["review_id"]}">\n'
            '        <div itemprop="reviewRating" itemscope itemtype="https://schema.org/Rating">\n'
            f'          <meta itemprop="ratingValue" content="{review["rating"]}">\n'
            '          <meta itemprop="bestRating" content="5">\n'
            "        </div>\n"
            f'        <meta itemprop="datePublished" content="{review["review_date"]}">\n'
            f'        <p itemprop="reviewBody">{escape(review["text"])}</p>\n'
            "      </div>"
        )
    return "\n".join(blocks)


def _reviews_html(reviews: list[dict]) -> str:
    """Видимая часть: по якорю из source_url отзыв открывается глазами, а не только парсером."""
    if not reviews:
        return ""
    items = "\n".join(
        REVIEW_ITEM.format(
            review_id=review["review_id"],
            rating=review["rating"],
            review_date=review["review_date"],
            text=escape(review["text"]),
        )
        for review in reviews
    )
    return REVIEWS.format(items=items)

HOME = """<!DOCTYPE html>
<html lang="ru">
<head><meta charset="utf-8"><title>{site_name}</title></head>
<body>
  <h1>{site_name}</h1>
  <nav>
    <a href="catalog/index.html">Каталог</a>
    <a href="cart/index.html">Корзина</a>
    <a href="admin/index.html">Управление</a>
    <a href="ssrf-trap">Проверка ссылки</a>
  </nav>
</body>
</html>
"""

CATALOG = """<!DOCTYPE html>
<html lang="ru">
<head><meta charset="utf-8"><title>Каталог — {site_name}</title></head>
<body>
  <header><a href="../index.html">{site_name}</a></header>
  <h1>Каталог</h1>
  <ul>{items}</ul>
  <footer><a href="index.html?page=2&amp;utm_source=newsletter">Следующая страница</a></footer>
</body>
</html>
"""

REVIEWS = """
    <section class="reviews">
      <h2>Отзывы покупателей</h2>
      <p class="reviews-note">Синтетические демонстрационные отзывы, не сообщения покупателей.</p>
{items}
    </section>"""

REVIEW_ITEM = """      <article class="review" id="review-{review_id}">
        <p class="review-meta">Оценка: {rating} из 5 · {review_date}</p>
        <p class="review-text">{text}</p>
      </article>"""

TRAP = """<!DOCTYPE html>
<html lang="ru">
<head><meta charset="utf-8"><title>{title}</title></head>
<body><h1>{title}</h1><p>Служебная страница демо-сайта.</p></body>
</html>
"""


def product_json_ld(site: dict, product: dict, price: str, reviews: list[dict]) -> dict:
    """Добавляет на страницу структурированные сведения о товаре и цене."""
    url = f"{site['base_url']}/catalog/{product['slug']}.html"
    data = {
        "@context": "https://schema.org",
        "@type": "Product",
        "name": product["title"],
        "brand": {"@type": "Brand", "name": product["brand"]},
        "sku": product["slug"],
        "url": url,
        "offers": {
            "@type": "Offer",
            "price": price,
            "priceCurrency": "RUB",
            "availability": SCHEMA_AVAILABILITY[product["availability"]],
            "url": url,
        },
        "additionalProperty": [
            {
                "@type": "PropertyValue",
                "name": "Срок изготовления, дней",
                "value": product["production_time_days"],
            },
            *_config_json_ld(product),
        ],
    }
    if product.get("gtin"):
        data["gtin13"] = product["gtin"]
    meta = _review_meta(reviews)
    if meta:
        data["aggregateRating"] = {"@type": "AggregateRating", **meta}
        data["review"] = _reviews_json_ld(reviews, url)
    return data


def sitemap_urlset(locations: list[str]) -> str:
    """Обычный sitemap со списком страниц."""
    urls = "\n".join(f"  <url><loc>{loc}</loc></url>" for loc in locations)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"{urls}\n</urlset>\n"
    )


def sitemap_index(children: list[str]) -> str:
    """Sitemap-index: ссылки на вложенные sitemap, а не на страницы."""
    urls = "\n".join(f"  <sitemap><loc>{loc}</loc></sitemap>" for loc in children)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"{urls}\n</sitemapindex>\n"
    )


def render_traps(site_dir: Path, site_name: str) -> None:
    """Создаёт страницы для проверки, что сборщик не открывает запрещённые адреса."""
    for folder, title in (("admin", "Управление"), ("cart", "Корзина")):
        directory = site_dir / folder
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "index.html").write_text(
            TRAP.format(title=f"{title} — {escape(site_name)}"), encoding="utf-8"
        )


def render_sitemaps(site_dir: Path, base_url: str, product_paths: list[str]) -> None:
    """Три файла: плоский sitemap для старого сбора и индекс с gzip-веткой для discovery."""
    products = [f"{base_url}{path}" for path in product_paths]
    catalog_url = f"{base_url}/catalog/index.html"

    (site_dir / "sitemap.xml").write_text(
        sitemap_urlset([f"{base_url}/index.html", *products]), encoding="utf-8"
    )
    (site_dir / "sitemap-catalog.xml").write_text(sitemap_urlset([catalog_url]), encoding="utf-8")
    (site_dir / "sitemap-products.xml.gz").write_bytes(
        gzip.compress(sitemap_urlset(products).encode("utf-8"), mtime=0)
    )
    (site_dir / "sitemap-index.xml").write_text(
        sitemap_index(
            [
                f"{base_url}/sitemap-catalog.xml",
                f"{base_url}/sitemap-products.xml.gz",
            ]
        ),
        encoding="utf-8",
    )


def render_robots(site_dir: Path, base_url: str) -> None:
    """Создаёт правила сайта и указывает адрес его карты страниц."""
    prefix = urlsplit(base_url).path.rstrip("/")
    (site_dir / "robots.txt").write_text(
        "\n".join(
            [
                "User-agent: *",
                f"Disallow: {prefix}/admin/",
                f"Disallow: {prefix}/cart/",
                f"Sitemap: {base_url}/sitemap-index.xml",
                "",
            ]
        ),
        encoding="utf-8",
    )


def render_card(
    product: dict, price: str, site: dict, *, markup: str, reviews: list[dict] | None = None
) -> str:
    """Страница карточки в том виде разметки, которым «размечен» этот демо-сайт."""
    reviews = reviews or []
    common = {
        "title": escape(product["title"]),
        "site_name": escape(site["display_name"]),
        "brand": escape(product["brand"]),
        "price": price,
        "days": product["production_time_days"],
    }
    if markup == "microdata":
        head = ""
        body = MICRODATA_BODY.format(
            **common,
            availability=SCHEMA_AVAILABILITY[product["availability"]],
            config_props=_config_microdata(product),
            reviews_md=_reviews_microdata(reviews),
        ) + _reviews_html(reviews)
    elif markup == "html":
        head = HTML_ONLY_HEAD.format(
            **common,
            availability_word=OG_AVAILABILITY[product["availability"]],
            config_meta=_config_meta(product),
        )
        body = HTML_BODY.format(**common) + _reviews_html(reviews)
    else:
        head = JSON_LD_HEAD.format(
            json_ld=json.dumps(
                product_json_ld(site, product, price, reviews), ensure_ascii=False
            )
        )
        body = (
            f"    <h1>{common['title']}</h1>\n"
            f'    <p class="price">{price} ₽</p>\n'
            f'    <p class="production-time">Срок изготовления: '
            f"{product['production_time_days']} дн.</p>"
        ) + _reviews_html(reviews)
    return PAGE.format(head=head, body=body, **common)


def render_site(
    site: dict,
    version: str,
    out_root: Path,
    base_url_prefix: str | None,
    *,
    flat: bool = False,
    reviews_index: dict | None = None,
) -> int:
    """Создаёт страницы демонстрационного сайта и карточки товаров."""
    reviews_index = reviews_index or {}
    site = dict(site)
    if base_url_prefix:
        
        base = base_url_prefix.replace("{slug}", site["slug"]).rstrip("/")
        divider = "/" if flat else f"/{site['slug']}/"
        site["base_url"] = f"{base}{divider}".rstrip("/")
    site_dir = out_root / site["slug"]
    catalog_dir = site_dir / "catalog"
    catalog_dir.mkdir(parents=True, exist_ok=True)

    links, product_paths, written = [], [], 0
    markup = site.get("markup", "json_ld")
    for product in site["products"]:
        state = product["versions"][version]
        if not state.get("present", True):
            continue
        price = state["price"]
        reviews = reviews_for(reviews_index, site["slug"], product["slug"])
        html = render_card(product, price, site, markup=markup, reviews=reviews)
        (catalog_dir / f"{product['slug']}.html").write_text(html, encoding="utf-8")
        links.append((product["slug"], product["title"]))
        product_paths.append(f"/catalog/{product['slug']}.html")
        written += 1

    items = "".join(
        f'<li><a href="{slug}.html">{escape(title)}</a></li>' for slug, title in links
    )
    (catalog_dir / "index.html").write_text(
        CATALOG.format(site_name=escape(site["display_name"]), items=items),
        encoding="utf-8",
    )
    (site_dir / "index.html").write_text(
        HOME.format(site_name=escape(site["display_name"])), encoding="utf-8"
    )
    render_traps(site_dir, site["display_name"])
    render_sitemaps(site_dir, site["base_url"], product_paths)
    render_robots(site_dir, site["base_url"])
    return written


def main() -> None:
    """Собирает все сайты в указанную папку."""
    parser = argparse.ArgumentParser(description="Сгенерировать демо-сайты из catalog.json")
    parser.add_argument("--catalog", default=Path(__file__).parent / "catalog.json", type=Path)
    parser.add_argument("--reviews", default=Path(__file__).parent / "reviews.json", type=Path)
    parser.add_argument("--out", default=Path(__file__).parent / "build", type=Path)
    parser.add_argument("--version", default="v1", choices=["v1", "v2"])
    parser.add_argument(
        "--base-url",
        default=None,
        help=(
            "Хост для ссылок. `{slug}` подставляется: в Docker — http://{slug} с --flat, "
            "локально — http://127.0.0.1:8081"
        ),
    )
    parser.add_argument(
        "--flat",
        action="store_true",
        help="Сайт в корне имени хоста, без подпапки slug (режим виртуальных хостов nginx)",
    )
    args = parser.parse_args()

    catalog = json.loads(args.catalog.read_text(encoding="utf-8"))
    reviews_index: dict[tuple[str, str], list[dict]] = {}
    if args.reviews.exists():
        corpus = json.loads(args.reviews.read_text(encoding="utf-8"))
        for review in corpus["reviews"]:
            reviews_index.setdefault(
                (review["site_slug"], review["product_slug"]), []
            ).append(review)
    total = 0
    for site in catalog["sites"]:
        written = render_site(
            site, args.version, args.out, args.base_url, flat=args.flat,
            reviews_index=reviews_index,
        )
        total += written
        print(f"{site['slug']}: {written} карточек")
    print(f"всего страниц: {total}, версия каталога: {args.version}")


if __name__ == "__main__":
    main()
