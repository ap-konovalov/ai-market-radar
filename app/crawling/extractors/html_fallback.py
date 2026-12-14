"""Ищет название и цену в разметке страницы, если специальных данных нет."""

from html.parser import HTMLParser

from app.crawling.extractors.canonical import read_canonical
from app.crawling.extractors.models import ExtractedProduct
from app.crawling.extractors.price import PriceReading, read_price
from app.storage.models.enums import AvailabilityStatus, ExtractionMethod

EXTRACTOR_VERSION = "html-1"

MAX_HTML_CHARS = 400_000
PRICE_ATTRIBUTES = ("data-price", "data-product-price", "data-amount")
PRICE_CLASS_HINTS = ("price", "цена")

AVAILABILITY_WORDS = {
    "instock": AvailabilityStatus.IN_STOCK,
    "in stock": AvailabilityStatus.IN_STOCK,
    "в наличии": AvailabilityStatus.IN_STOCK,
    "outofstock": AvailabilityStatus.OUT_OF_STOCK,
    "out of stock": AvailabilityStatus.OUT_OF_STOCK,
    "нет в наличии": AvailabilityStatus.OUT_OF_STOCK,
    "preorder": AvailabilityStatus.PREORDER,
    "под заказ": AvailabilityStatus.PREORDER,
    "madetoorder": AvailabilityStatus.MADE_TO_ORDER,
    "made to order": AvailabilityStatus.MADE_TO_ORDER,
}


class _PageFields(HTMLParser):
    """Собирает то, что видно без разметки: метатеги, h1, title, элементы с ценой."""

    def __init__(self) -> None:
        """Подготавливает сборщик сведений о товаре на странице."""
        super().__init__(convert_charrefs=True)
        self.meta: dict[str, str] = {}
        self.h1: str | None = None
        self.title: str | None = None
        self.price_attributes: list[str] = []
        self.price_texts: list[str] = []
        self._frames: list[tuple[str, str | None, list[str]]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Ищет сведения о товаре в открывающем теге страницы."""
        attributes = dict(attrs)
        if tag == "meta":
            self._read_meta(attributes)
            return
        for name in PRICE_ATTRIBUTES:
            value = (attributes.get(name) or "").strip()
            if value:
                self.price_attributes.append(value)
        self._frames.append((tag, self._kind(tag, attributes), []))

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Обрабатывает одиночный тег страницы, например тег изображения."""
        if tag == "meta":
            self._read_meta(dict(attrs))

    def handle_data(self, data: str) -> None:
        """Добавляет текст страницы к текущему полю товара."""
        for _, kind, buffer in self._frames:
            if kind is not None:
                buffer.append(data)

    def handle_endtag(self, tag: str) -> None:
        """Завершает чтение поля при закрытии тега."""
        index = next(
            (i for i in range(len(self._frames) - 1, -1, -1) if self._frames[i][0] == tag),
            None,
        )
        if index is None:
            return
        while len(self._frames) > index:
            self._finish(self._frames.pop())

    def _read_meta(self, attributes: dict[str, str | None]) -> None:
        """Читает сведения о товаре из метатегов страницы."""
        key = (attributes.get("property") or attributes.get("name") or "").strip().lower()
        value = (attributes.get("content") or "").strip()
        if key and value and key not in self.meta:
            self.meta[key] = value

    @staticmethod
    def _kind(tag: str, attributes: dict[str, str | None]) -> str | None:
        """Определяет, содержит ли элемент название, заголовок или цену."""
        classes = (attributes.get("class") or "").lower()
        if any(hint in classes for hint in PRICE_CLASS_HINTS):
            return "price"
        if tag in {"h1", "title"}:
            return tag
        return None

    def _finish(self, frame: tuple[str, str | None, list[str]]) -> None:
        """Сохраняет найденное значение поля товара."""
        _, kind, buffer = frame
        text = " ".join("".join(buffer).split()) or None
        if text is None:
            return
        if kind == "title" and self.title is None:
            self.title = text
        elif kind == "h1" and self.h1 is None:
            self.h1 = text
        elif kind == "price":
            self.price_texts.append(text)


def _availability(value: str | None) -> AvailabilityStatus:
    """og:availability пишут и как InStock, и как «В наличии»; неизвестное — unknown."""
    if not value:
        return AvailabilityStatus.UNKNOWN
    lowered = value.strip().lower()
    return (
        AVAILABILITY_WORDS.get(lowered.rsplit("/", 1)[-1])
        or AVAILABILITY_WORDS.get(lowered)
        or AvailabilityStatus.UNKNOWN
    )


def _price(fields: _PageFields) -> tuple[PriceReading, str | None, str | None]:
    """Цена по порядку: data-атрибут → product:price:amount → текст с классом price."""
    currency = fields.meta.get("product:price:currency")
    candidates = [(raw, "data-атрибут") for raw in fields.price_attributes[:1]]
    amount_meta = fields.meta.get("product:price:amount")
    if amount_meta:
        candidates.append((amount_meta, "meta product:price:amount"))
    candidates.extend((raw, "элемент с классом price") for raw in fields.price_texts[:1])

    for raw, source in candidates:
        reading = read_price(raw, currency_hint=currency)
        if reading.amount is not None:
            return reading, raw, source
    return read_price(None, currency_hint=currency), None, None


PRODUCT_TYPE_WORDS = {
    "photo_album": ("фотоальбом", "album"),
    "family_book": ("родов", "family"),
    "coin_album": ("монет", "coin"),
}


def _config_attributes(fields: "_PageFields") -> dict[str, object]:
    """Ключи конфигурации из og/product:* и data-* атрибутов, если сайт их размечивает."""
    mapping = {
        "product_type": ("product:type", "product_type", "og:product_type"),
        "format": ("product:format", "product_format"),
        "cover_material": ("product:material", "product_material"),
        "volume_pages": ("product:volume", "product_volume_pages"),
        "personalization": ("product:personalization",),
    }
    found: dict[str, object] = {}
    for key, names in mapping.items():
        for name in names:
            value = fields.meta.get(name)
            if value:
                found[key] = value
                break
    return found


def extract_products(html: str, page_url: str) -> list[ExtractedProduct]:
    """Ищет карточки товаров в обычной разметке страницы."""
    fields = _PageFields()
    fields.feed(html[:MAX_HTML_CHARS])
    fields.close()

    title = fields.meta.get("og:title") or fields.h1 or fields.title
    reading, price_raw, price_source = _price(fields)
    is_product = fields.meta.get("og:type", "").lower() == "product"
    
    if not title or (reading.amount is None and not is_product):
        return []

    canonical = read_canonical(html, page_url)
    availability = _availability(fields.meta.get("og:availability"))
    original = read_price(
        fields.meta.get("product:original_price:amount"), currency_hint=reading.currency
    )
    description = fields.meta.get("og:description") or fields.meta.get("description")
    image = fields.meta.get("og:image")
    brand = fields.meta.get("product:brand")
    category = fields.meta.get("product:category") or fields.meta.get("og:category")
    config_attributes = _config_attributes(fields)

    sources: dict[str, str] = {"title": "og:title|h1|title", "product_url": canonical.source}
    if price_source:
        sources["price"] = price_source
    if reading.currency:
        sources["currency"] = "product:price:currency"
    if availability is not AvailabilityStatus.UNKNOWN:
        sources["availability"] = "og:availability"
    if original.amount is not None:
        sources["original_price"] = "product:original_price:amount"
    if description:
        sources["description"] = "og:description|description"
    if brand:
        sources["brand"] = "product:brand"
    if image:
        sources["images"] = "og:image"
    if category:
        sources["category"] = "product:category"
    if config_attributes:
        sources["config"] = "product:*"

    notes = ["данных Schema.org нет: поля взяты из Open Graph и HTML"]
    if reading.amount is not None and reading.price_type.value != "regular":
        notes.append(f"цена прочитана как {reading.price_type.value}: в Price Index не идёт")

    return [
        ExtractedProduct(
            title=title,
            product_url=canonical.url,
            price=reading.amount,
            currency=reading.currency,
            availability=availability,
            method=ExtractionMethod.HTML,
            price_type=reading.price_type,
            original_price=original.amount,
            brand=brand,
            description=description,
            category=category,
            price_text=price_raw,
            images=[image] if image else [],
            field_sources=sources,
            notes=notes,
            config_attributes=config_attributes,
        )
    ]
