"""Сопоставляет категории товаров, указанные разными сайтами."""

from app.catalog.normalization import ConfigKeys


TAXONOMY: tuple[dict[str, str], ...] = (
    {"slug": "photo_album", "name": "Фотоальбомы"},
    {"slug": "family_book", "name": "Родовые и персональные книги"},
    {"slug": "photo_book", "name": "Фотокниги"},
    {"slug": "coin_album", "name": "Папки-альбомы для монет и банкнот"},
    {"slug": "document_folder", "name": "Папки для бумаг"},
    {"slug": "photo_frame", "name": "Фоторамки"},
    {"slug": "case_packaging", "name": "Ларцы, шкатулки, футляры"},
    {"slug": "coin_sheets", "name": "Листы для монет «Оптима»"},
)


TYPE_TO_SLUG = {node["slug"]: node["slug"] for node in TAXONOMY}


def category_for(keys: ConfigKeys, category_raw: str | None = None) -> str | None:
    """Подкатегория по типу изделия, а если его нет — по сырой категории сайта.

    Возвращает slug или None, если определить нельзя: тогда карточка остаётся без категории,
    а не получает наугад первую.
    """
    if keys.product_type and keys.product_type in TYPE_TO_SLUG:
        return TYPE_TO_SLUG[keys.product_type]
    if category_raw:
        lowered = category_raw.lower()
        for node in TAXONOMY:
            if node["name"].lower() in lowered or node["slug"] in lowered:
                return node["slug"]
    return None
