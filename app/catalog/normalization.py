"""Приводит названия и характеристики товаров к общему виду для сравнения."""

import re
from dataclasses import dataclass

GTIN_LENGTHS = frozenset({8, 12, 13, 14})


_NON_ALNUM = re.compile(r"[^0-9a-zа-я]+", re.IGNORECASE)
_SPACES = re.compile(r"\s+")


_FORMAT_A = re.compile(r"\bа\s*([345])\b", re.IGNORECASE)
_FORMAT_DIM = re.compile(r"(\d+)\s*[×xх]\s*(\d+)", re.IGNORECASE)

_VOLUME = re.compile(r"(\d+)\s*(?:лист|страниц|стр)\w*", re.IGNORECASE)

_PRODUCT_TYPE_HINTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("coin_album", ("монет", "оптима", "банкнот", "нумизмат")),
    ("family_book", ("родов", "мемуар", "семейн")),
    ("photo_book", ("фотокниг", "фотокнига")),
    ("photo_frame", ("фоторамк", "рамка", "рамк")),
    ("case_packaging", ("футляр", "ларец", "шкатул", "обложк")),
    ("document_folder", ("папка для бумаг", "папка для документ", "документ")),
    ("photo_album", ("фотоальбом", "альбом")),
)

_NATURAL_LEATHER = ("натуральн", "нат. кож")
_ECO_LEATHER = ("эко", "искусствен", "экокож")


def normalize_brand(raw: str | None) -> str | None:
    """Бренд → нижний регистр без лишних пробелов и кавычек. «Кожа и буквы» → «кожа и буквы»."""
    if not raw:
        return None
    cleaned = raw.replace("«", "").replace("»", "").replace('"', "")
    cleaned = _SPACES.sub(" ", cleaned).strip().lower()
    return cleaned or None


def normalize_identifier(raw: str | None) -> str | None:
    """Артикул/MPN/SKU → верхний регистр, только буквы и цифры.

    «K&B-12/А» и «kb 12 а» дают одно значение: разделители в артикулах ничего не значат.
    """
    if not raw:
        return None
    cleaned = _NON_ALNUM.sub("", raw).upper()
    return cleaned or None


def gtin_checksum_valid(gtin: str | None) -> bool:
    """Проверка контрольной цифры GTIN по модулю 10 (GS1).

    Именно проверка, а не «похоже на 13 цифр»: иначе опечатка в разметке свяжет чужие товары.
    """
    if not gtin or not gtin.isdigit() or len(gtin) not in GTIN_LENGTHS:
        return False
    digits = [int(char) for char in gtin]
    body, check = digits[:-1], digits[-1]
    total = sum(digit * (3 if index % 2 == 0 else 1) for index, digit in enumerate(reversed(body)))
    return (10 - total % 10) % 10 == check


def normalize_gtin(raw: str | None) -> str | None:
    """Валидный GTIN без пробелов; невалидный или пустой → None."""
    if not raw:
        return None
    digits = re.sub(r"\D", "", raw)
    return digits if gtin_checksum_valid(digits) else None


def normalize_name(raw: str | None) -> str:
    """Название для сравнения: нижний регистр, одна строка, без кавычек и лишних знаков."""
    if not raw:
        return ""
    cleaned = raw.replace("«", "").replace("»", "").replace('"', "")
    cleaned = _NON_ALNUM.sub(" ", cleaned)
    return _SPACES.sub(" ", cleaned).strip().lower()


@dataclass(frozen=True)
class ConfigKeys:
    """Ключи конфигурации изделия. None — характеристика не извлечена."""

    product_type: str | None = None
    format: str | None = None
    cover_material: str | None = None
    volume_pages: int | None = None
    personalization: str | None = None

    def as_dict(self) -> dict[str, object]:
        """Только заполненные ключи — для attributes_json и сравнения."""
        return {
            name: value
            for name, value in (
                ("product_type", self.product_type),
                ("format", self.format),
                ("cover_material", self.cover_material),
                ("volume_pages", self.volume_pages),
                ("personalization", self.personalization),
            )
            if value is not None
        }

    def is_complete(self, *, require_volume: bool = True) -> bool:
        """Все ключевые ключи извлечены — только тогда возможна привязка к RC."""
        keys = (self.product_type, self.format, self.cover_material, self.personalization)
        if require_volume:
            keys = (*keys, self.volume_pages)
        return None not in keys


def _detect_product_type(text: str) -> str | None:
    """Тип изделия по словам в названии/категории."""
    lowered = text.lower()
    for product_type, hints in _PRODUCT_TYPE_HINTS:
        if any(hint in lowered for hint in hints):
            return product_type
    return None


def _detect_format(text: str) -> str | None:
    """Формат: «А4», «28×28», «10×15» или стандарт «Оптима» — приводится к одному виду."""
    match = _FORMAT_A.search(text)
    if match:
        return f"A{match.group(1)}"
    match = _FORMAT_DIM.search(text)
    if match:
        first, second = int(match.group(1)), int(match.group(2))
        return f"{first}x{second}"
    lowered = text.lower()
    for alias, canonical in FORMAT_ALIASES.items():
        if alias in lowered:
            return canonical
    return None


def _detect_material(text: str) -> str | None:
    """Материал обложки: натуральная кожа важнее слова «эко» в том же названии."""
    lowered = text.lower()
    if any(hint in lowered for hint in _ECO_LEATHER):
        return "eco_leather"
    if any(hint in lowered for hint in _NATURAL_LEATHER) or "кожа" in lowered:
        return "natural_leather"
    return None


def _detect_volume(text: str) -> int | None:
    """Объём в листах/страницах: «60 листов» → 60."""
    match = _VOLUME.search(text)
    return int(match.group(1)) if match else None


def _detect_personalization(text: str) -> str | None:
    """Именная персонализация в цене: монограмма, имя, гравировка, тиснение имени."""
    lowered = text.lower()
    if any(word in lowered for word in ("монограмм", "гравиров", "имя", "имени")):
        return "name_or_monogram"
    
    return "none"


def extract_config_keys(
    *,
    title: str | None,
    category: str | None = None,
    attributes: dict[str, object] | None = None,
) -> ConfigKeys:
    """Находит характеристики товара в данных страницы, а если их там нет — в названии товара."""
    attributes = attributes or {}
    text = " ".join(part for part in (title or "", category or "") if part)

    def pick(key: str) -> object:
        return attributes.get(key)

    product_type = pick("product_type") or _detect_product_type(text)
    fmt = pick("format") or _detect_format(text)
    material = pick("cover_material") or _detect_material(text)
    volume_raw = pick("volume_pages")
    if volume_raw is not None:
        try:
            volume = int(volume_raw)
        except (TypeError, ValueError):
            volume = None
    else:
        volume = _detect_volume(text)
    personalization = pick("personalization") or _detect_personalization(text)

    return ConfigKeys(
        product_type=str(product_type) if product_type else None,
        format=str(fmt) if fmt else None,
        cover_material=str(material) if material else None,
        volume_pages=volume,
        personalization=str(personalization) if personalization else None,
    )


@dataclass(frozen=True)
class ReferenceConfig:
    """Эталонная конфигурация RC-1…RC-5."""

    id: str
    product_type: str
    format: str
    cover_material: str
    volume_pages: int | None
    personalization: str

    def matches(self, keys: ConfigKeys) -> bool:
        """Все ключевые характеристики совпадают; объём сравнивается, если он задан у RC."""
        if not keys.is_complete(require_volume=self.volume_pages is not None):
            return False
        if keys.product_type != self.product_type:
            return False
        if keys.format != self.format:
            return False
        if keys.cover_material != self.cover_material:
            return False
        if self.volume_pages is not None and keys.volume_pages != self.volume_pages:
            return False
        return keys.personalization == self.personalization




REFERENCE_CONFIGS: tuple[ReferenceConfig, ...] = (
    ReferenceConfig("RC-1", "photo_album", "A4", "natural_leather", 40, "none"),
    ReferenceConfig("RC-2", "photo_album", "A4", "natural_leather", 80, "none"),
    ReferenceConfig("RC-3", "photo_album", "28x28", "natural_leather", 80, "name_or_monogram"),
    ReferenceConfig("RC-4", "family_book", "A4", "natural_leather", 400, "none"),
    ReferenceConfig("RC-5", "coin_album", "optima", "natural_leather", None, "name_or_monogram"),
)


FORMAT_ALIASES = {"оптима": "optima"}


def resolve_reference_config(
    keys: ConfigKeys, *, reference: tuple[ReferenceConfig, ...] = REFERENCE_CONFIGS
) -> ReferenceConfig | None:
    """Первая эталонная конфигурация, совпавшая по всем ключам, или None."""
    for config in reference:
        if config.matches(keys):
            return config
    return None
