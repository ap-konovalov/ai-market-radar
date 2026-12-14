"""Преобразует текст с ценой в сумму, валюту и вид цены."""

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from app.storage.models.enums import PriceType

CURRENCY_BY_TOKEN = {
    "₽": "RUB",
    "руб": "RUB",
    "руб.": "RUB",
    "р.": "RUB",
    "rub": "RUB",
    "rur": "RUB",
    "$": "USD",
    "usd": "USD",
    "€": "EUR",
    "eur": "EUR",
    "₸": "KZT",
    "kzt": "KZT",
}

FROM_PREFIX = re.compile(r"^\s*(?:от|from)\b", re.IGNORECASE)
RANGE = re.compile(r"\d[\d\s\u00a0\u202f.,]*\d\s*[-–—]\s*\d|\bдо\b\s*\d", re.IGNORECASE)
NUMBER = re.compile(r"\d[\d\s\u00a0\u202f.,]*\d|\d")
CURRENCY = re.compile(r"(₽|руб\.?|р\.|rub|rur|\$|usd|€|eur|₸|kzt)", re.IGNORECASE)

MAX_RAW_TEXT = 200


@dataclass(frozen=True)
class PriceReading:
    """Одно прочтение цены: что получилось, в какой валюте и какого рода это цена."""

    amount: Decimal | None
    currency: str | None
    price_type: PriceType
    raw_text: str | None


def _to_decimal(raw: str) -> Decimal | None:
    """«12 900», «12 900,00», «12,900.00» → Decimal; мусор → None.

    Если в строке оба разделителя, десятичный тот, что стоит правее: «1.290,50»
    по-русски и «1,290.50» по-английски дают одно и то же число.
    """
    cleaned = raw.replace("\u00a0", "").replace("\u202f", "").replace(" ", "").strip(" .,")
    if not cleaned:
        return None
    if "," in cleaned and "." in cleaned:
        if cleaned.rfind(",") > cleaned.rfind("."):
            cleaned = cleaned.replace(".", "").replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    elif "," in cleaned:
        cleaned = cleaned.replace(",", ".")
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return None


def detect_currency(text: str | None) -> str | None:
    """Валюта по символу или слову рядом с ценой; неизвестная — None, а не догадка."""
    if not text:
        return None
    match = CURRENCY.search(text)
    if match is None:
        return None
    token = match.group(1).lower().rstrip(".")
    return CURRENCY_BY_TOKEN.get(token) or CURRENCY_BY_TOKEN.get(f"{token}.")


def read_price(text: str | None, *, currency_hint: str | None = None) -> PriceReading:
    """Разбирает цену из текста страницы. Валюта из hint только подтверждает, не заменяет."""
    raw = (text or "").strip()[:MAX_RAW_TEXT] or None
    if not raw:
        return PriceReading(None, currency_hint, PriceType.UNKNOWN, None)

    match = NUMBER.search(raw)
    amount = _to_decimal(match.group(0)) if match else None
    if amount is None:
        return PriceReading(None, currency_hint, PriceType.UNKNOWN, raw)

    
    if RANGE.search(raw):
        price_type = PriceType.UNKNOWN
    elif FROM_PREFIX.search(raw):
        price_type = PriceType.FROM
    else:
        price_type = PriceType.REGULAR
    return PriceReading(amount, detect_currency(raw) or currency_hint, price_type, raw)


def read_price_value(value: object, *, currency_hint: str | None = None) -> PriceReading:
    """Разбирает цену из структурированных данных: число, строка или Decimal."""
    if value is None or isinstance(value, bool):
        return PriceReading(None, currency_hint, PriceType.UNKNOWN, None)
    if isinstance(value, Decimal):
        return PriceReading(value, currency_hint, PriceType.REGULAR, str(value))
    if isinstance(value, int | float):
        return PriceReading(Decimal(str(value)), currency_hint, PriceType.REGULAR, str(value))
    return read_price(str(value), currency_hint=currency_hint)
