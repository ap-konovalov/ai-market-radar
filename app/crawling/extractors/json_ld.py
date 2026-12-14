"""Извлекает товары и цены из структурированных данных страницы."""

import json
from html.parser import HTMLParser

from app.crawling.extractors.models import ExtractedProduct
from app.crawling.extractors.price import read_price_value
from app.storage.models.enums import AvailabilityStatus, ExtractionMethod, PriceType

EXTRACTOR_VERSION = "json-ld-2"

AVAILABILITY_BY_SCHEMA_SUFFIX = {
    "InStock": AvailabilityStatus.IN_STOCK,
    "LimitedAvailability": AvailabilityStatus.IN_STOCK,
    "OnlineOnly": AvailabilityStatus.IN_STOCK,
    "OutOfStock": AvailabilityStatus.OUT_OF_STOCK,
    "SoldOut": AvailabilityStatus.OUT_OF_STOCK,
    "PreOrder": AvailabilityStatus.PREORDER,
    "BackOrder": AvailabilityStatus.PREORDER,
    "MadeToOrder": AvailabilityStatus.MADE_TO_ORDER,
}

PRODUCT_TYPES = {"Product", "ProductGroup"}


class _ScriptCollector(HTMLParser):
    """Собирает содержимое тегов script с типом application/ld+json."""

    def __init__(self) -> None:
        """Подготавливает сборщик структурированных данных о товаре."""
        super().__init__()
        self.blocks: list[str] = []
        self._inside = False
        self._buffer: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Начинает читать данные о товаре из тега script."""
        if tag != "script":
            return
        attributes = dict(attrs)
        if (attributes.get("type") or "").lower() == "application/ld+json":
            self._inside = True
            self._buffer = []

    def handle_endtag(self, tag: str) -> None:
        """Завершает чтение данных из тега script."""
        if tag == "script" and self._inside:
            self.blocks.append("".join(self._buffer))
            self._inside = False

    def handle_data(self, data: str) -> None:
        """Добавляет очередную часть данных о товаре."""
        if self._inside:
            self._buffer.append(data)


def _iter_nodes(payload: object) -> list[dict]:
    """Разворачивает @graph и массивы в плоский список словарей."""
    if isinstance(payload, list):
        return [node for item in payload for node in _iter_nodes(item)]
    if not isinstance(payload, dict):
        return []
    if "@graph" in payload:
        return _iter_nodes(payload["@graph"])
    return [payload]


def _types(node: dict) -> set[str]:
    """@type бывает строкой или списком: ["Product","IndividualProduct"]."""
    value = node.get("@type")
    if isinstance(value, list):
        return {str(item).rsplit("/", 1)[-1] for item in value}
    return {str(value or "").rsplit("/", 1)[-1]}


def _text(value: object) -> str | None:
    """Любое поле-строка → обрезанный текст; пустое → None."""
    if not isinstance(value, str):
        return None
    return value.strip() or None


def _name(value: object) -> str | None:
    """Поле бывает строкой или объектом с name: brand, category, seller."""
    if isinstance(value, dict):
        return _text(value.get("name"))
    return _text(value)


def _offers(raw: object) -> list[dict]:
    """Offer, AggregateOffer и их списки в одном виде; прочее отбрасывается."""
    if isinstance(raw, list):
        return [item for item in raw if isinstance(item, dict)]
    if isinstance(raw, dict):
        return [raw]
    return []


def _availability(value: object) -> AvailabilityStatus:
    """Преобразует указание о наличии товара в понятный приложению статус."""
    suffix = str(value or "").rsplit("/", 1)[-1]
    return AVAILABILITY_BY_SCHEMA_SUFFIX.get(suffix, AvailabilityStatus.UNKNOWN)


def _production_days(properties: object) -> int | None:
    """Ищет на странице срок изготовления товара."""
    if not isinstance(properties, list):
        return None
    for prop in properties:
        if not isinstance(prop, dict):
            continue
        if "срок" not in str(prop.get("name", "")).lower():
            continue
        try:
            return int(prop.get("value"))
        except (TypeError, ValueError):
            return None
    return None



CONFIG_PROPERTY_NAMES = {
    "product_type": ("тип изделия", "product_type", "тип"),
    "format": ("формат", "format"),
    "cover_material": ("материал", "cover_material"),
    "volume_pages": ("объём", "объем", "volume", "volume_pages", "страниц", "листов"),
    "personalization": ("персонализация", "personalization"),
}


def _config_attributes(properties: object) -> dict[str, object]:
    """Читает характеристики товара из дополнительных сведений на странице."""
    if not isinstance(properties, list):
        return {}
    found: dict[str, object] = {}
    for prop in properties:
        if not isinstance(prop, dict):
            continue
        name = str(prop.get("name", "")).strip().lower()
        value = prop.get("value")
        if value in (None, ""):
            continue
        for key, aliases in CONFIG_PROPERTY_NAMES.items():
            if any(alias in name for alias in aliases):
                found[key] = value
                break
    return found


def _images(raw: object) -> list[str]:
    """image — строка, список строк или объект ImageObject."""
    items = raw if isinstance(raw, list) else [raw]
    result: list[str] = []
    for item in items:
        url = item.get("url") if isinstance(item, dict) else item
        text = _text(url)
        if text and text not in result:
            result.append(text)
    return result


def _list_price(specification: object) -> object | None:
    """Старая цена — только из priceSpecification с явным ListPrice в priceType."""
    items = specification if isinstance(specification, list) else [specification]
    for item in items:
        if not isinstance(item, dict):
            continue
        spec_types = _types(item) | {str(item.get("priceType") or "").rsplit("/", 1)[-1]}
        if spec_types & {"ListPrice", "StrikethroughPrice"}:
            return item.get("price")
    return None


def _from_offer(
    node: dict,
    offer: dict,
    page_url: str,
    *,
    inherited: dict | None = None,
    method: ExtractionMethod = ExtractionMethod.JSON_LD,
) -> ExtractedProduct:
    """Собирает карточку из Product/варианта и одного его Offer или AggregateOffer."""
    inherited = inherited or {}
    aggregate = "AggregateOffer" in _types(offer)
    currency_hint = _text(offer.get("priceCurrency")) or inherited.get("currency")
    sources: dict[str, str] = {}
    notes: list[str] = []
    price_type = PriceType.UNKNOWN
    price_value: object = None

    if aggregate:
        price_value = offer.get("lowPrice")
        price_type = PriceType.FROM
        notes.append("цена «от…» из AggregateOffer: в Price Index не идёт")
    else:
        price_value = offer.get("price")
        if offer.get("priceType") in {"https://schema.org/ListPrice", "ListPrice"}:
            notes.append("priceType=ListPrice: это не текущая цена продажи")

    reading = read_price_value(price_value, currency_hint=currency_hint)
    if reading.amount is not None:
        price_type = reading.price_type if not aggregate else PriceType.FROM
        sources["price"] = "offers.lowPrice" if aggregate else "offers.price"
    if reading.currency:
        sources["currency"] = "offers.priceCurrency"

    title = _text(node.get("name")) or inherited.get("title") or ""
    if title:
        sources["title"] = "name"
    availability = _availability(offer.get("availability"))
    if availability is AvailabilityStatus.UNKNOWN and inherited.get("availability"):
        availability = inherited["availability"]
    if availability is not AvailabilityStatus.UNKNOWN:
        sources["availability"] = "offers.availability"

    original = _list_price(offer.get("priceSpecification"))
    original_reading = read_price_value(original, currency_hint=currency_hint)
    if original_reading.amount is not None:
        sources["original_price"] = "offers.priceSpecification[].price"

    images = _images(node.get("image")) or list(inherited.get("images") or [])
    if images:
        sources["images"] = "image"
    brand = _name(node.get("brand")) or inherited.get("brand")
    if brand:
        sources["brand"] = "brand.name"
    gtin = _text(node.get("gtin13") or node.get("gtin") or node.get("gtin14"))
    if gtin:
        sources["gtin"] = "gtin13"
    sku = _text(node.get("sku"))
    if sku:
        sources["sku"] = "sku"
    mpn = _text(node.get("mpn"))
    if mpn:
        sources["mpn"] = "mpn"
    model = _text(node.get("model")) or _text(node.get("modelName"))
    if model:
        sources["model"] = "model"
    description = _text(node.get("description"))
    if description:
        sources["description"] = "description"
    category = _name(node.get("category")) or inherited.get("category")
    if category:
        sources["category"] = "category"
    config_attributes = _config_attributes(node.get("additionalProperty"))
    if config_attributes:
        sources["config"] = "additionalProperty"
    days = _production_days(node.get("additionalProperty"))
    if days is None:
        days = inherited.get("production_time_days")
    if days is not None:
        sources["production_time_days"] = "additionalProperty"

    offers_total = len(_offers(node.get("offers")))
    if offers_total > 1:
        notes.append(f"у товара {offers_total} предложения: взято первое")

    return ExtractedProduct(
        title=title,
        product_url=_text(offer.get("url")) or _text(node.get("url")) or page_url,
        price=reading.amount,
        currency=reading.currency,
        availability=availability,
        method=method,
        price_type=price_type,
        original_price=original_reading.amount,
        brand=brand,
        gtin=gtin,
        sku=sku,
        mpn=mpn,
        model=model,
        description=description,
        category=category,
        production_time_days=days,
        price_text=reading.raw_text,
        images=images,
        field_sources=sources,
        notes=notes,
        config_attributes=config_attributes,
    )


def _variants(node: dict) -> list[dict]:
    """hasVariant бывает списком или одиночным объектом; всё, что не словарь, отбрасывается."""
    raw = node.get("hasVariant")
    items = raw if isinstance(raw, list) else [raw]
    return [item for item in items if isinstance(item, dict)]


def products_from_nodes(
    nodes: list[dict], page_url: str, *, method: ExtractionMethod
) -> list[ExtractedProduct]:
    """Преобразует найденные сведения о товарах в карточки каталога."""
    products: list[ExtractedProduct] = []
    for node in nodes:
        node_types = _types(node)
        if not node_types & PRODUCT_TYPES:
            continue
        offers = _offers(node.get("offers"))
        
        if not offers and not ("ProductGroup" in node_types and _variants(node)):
            continue
        if "ProductGroup" in node_types:
            products.extend(_extract_group(node, offers, page_url, method=method))
            continue
        for offer in offers:
            products.append(_from_offer(node, offer, page_url, method=method))
    return products


def extract_products(html: str, page_url: str) -> list[ExtractedProduct]:
    """Возвращает карточки со страницы; пустой список — разметки Product нет."""
    collector = _ScriptCollector()
    collector.feed(html)

    nodes: list[dict] = []
    for block in collector.blocks:
        try:
            payload = json.loads(block)
        except json.JSONDecodeError:
            continue
        nodes.extend(_iter_nodes(payload))
    return products_from_nodes(nodes, page_url, method=ExtractionMethod.JSON_LD)


def _extract_group(
    group: dict, offers: list[dict], page_url: str, *, method: ExtractionMethod
) -> list[ExtractedProduct]:
    """ProductGroup: каждый вариант — отдельная карточка, общие поля берутся у группы.

    Свернуть варианты в один товар нельзя: «чёрный 2 л» и «белый 2 л» — разные Product,
    иначе Price Index сравнит разные комплектации.
    """
    variants = _variants(group)
    inherited = {
        "title": _text(group.get("name")),
        "brand": _name(group.get("brand")),
        "category": _name(group.get("category")),
        "images": _images(group.get("image")),
        "currency": None,
        "availability": AvailabilityStatus.UNKNOWN,
        "production_time_days": _production_days(group.get("additionalProperty")),
    }
    if not variants:
        return [
            _from_offer(group, offer, page_url, inherited=inherited, method=method)
            for offer in offers
        ]

    cards: list[ExtractedProduct] = []
    for variant in variants:
        merged = {**group, **variant}
        variant_offers = _offers(variant.get("offers")) or offers
        for offer in variant_offers:
            cards.append(
                _from_offer(merged, offer, page_url, inherited=inherited, method=method)
            )
    return cards
