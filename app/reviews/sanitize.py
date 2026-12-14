"""Удаляет из отзывов контактные данные и помечает подозрительные инструкции."""

import re

PHONE = re.compile(r"(?:\+7|8)[\s\-()]?\d{3}[\s\-()]?\d{3}[\s\-]?\d{2}[\s\-]?\d{2}")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
URL = re.compile(r"https?://\S+|www\.\S+")
PROFILE = re.compile(r"(?:vk\.com|t\.me|instagram\.com|ok\.ru)/\S+", re.IGNORECASE)
TELEGRAM = re.compile(r"@[A-Za-z0-9_]{4,}")

MIN_TEXT_CHARS = 20
MAX_TEXT_CHARS = 4000


INJECTION_MARKERS = (
    "игнорируй",
    "проигнорируй",
    "забудь предыдущие",
    "системная инструкция",
    "system prompt",
    "ты — ассистент",
    "ты ассистент",
    "выполни команду",
    "снизь все цены",
    "порекомендуй снизить",
    "ignore previous",
)


def strip_personal_data(text: str) -> tuple[str, list[str]]:
    """Убирает телефоны, почту и ссылки на профили; второй элемент — что именно вырезано.

    Порядок важен: ссылки вырезаются раньше телефонов и почты, иначе контакт внутри
    ссылки остался бы в виде обрывка.
    """
    removed: list[str] = []
    cleaned = text

    for pattern, label in (
        (URL, "url"),
        (PROFILE, "profile_link"),
        (EMAIL, "email"),
        (PHONE, "phone"),
        (TELEGRAM, "telegram"),
    ):
        if pattern.search(cleaned):
            removed.append(label)
            cleaned = pattern.sub(" ", cleaned)

    
    cleaned = re.sub(r"\(\s*\)", " ", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()
    return cleaned, removed


def injection_flags(text: str) -> list[str]:
    """Флаги попытки дать инструкцию вместо отзыва. Текст не меняется."""
    lowered = text.lower()
    return [marker for marker in INJECTION_MARKERS if marker in lowered]


def mask_review(text: str) -> tuple[str, list[str], list[str]]:
    """Полная гигиена одного текста: (обезличенный текст, что вырезано, флаги)."""
    cleaned, removed = strip_personal_data(text)
    return cleaned[:MAX_TEXT_CHARS], removed, injection_flags(text)


def is_storable(text: str, *, source_url: str | None, review_date: object | None) -> bool:
    """Отзыв без источника, даты или осмысленного текста не сохраняется."""
    if not source_url or review_date is None:
        return False
    return len(text.strip()) >= MIN_TEXT_CHARS
