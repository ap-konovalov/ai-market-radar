"""Нормализация и эталонные конфигурации."""

import pytest

from app.catalog.normalization import (
    REFERENCE_CONFIGS,
    ConfigKeys,
    extract_config_keys,
    gtin_checksum_valid,
    normalize_brand,
    normalize_gtin,
    normalize_identifier,
    normalize_name,
    resolve_reference_config,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Кожа и буквы", "кожа и буквы"),
        ("Мастерская «Кожа и буквы»", "мастерская кожа и буквы"),
        ('  "Артель"  ', "артель"),
        (None, None),
        ("   ", None),
    ],
)
def test_normalize_brand(raw: str | None, expected: str | None) -> None:
    assert normalize_brand(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("K&B-12/А", "KB12А"),
        ("kb 12 a", "KB12A"),
        ("", None),
        (None, None),
    ],
)
def test_normalize_identifier(raw: str | None, expected: str | None) -> None:
    assert normalize_identifier(raw) == expected


def test_normalize_name_collapses_whitespace_and_case() -> None:
    assert normalize_name("Фотоальбом  А4, «кожа»") == "фотоальбом а4 кожа"


@pytest.mark.parametrize(
    ("code", "valid"),
    [
        ("4601234567893", True),
        ("4601234567909", True),
        ("4601234567916", True),
        ("4601234567890", False),
        ("123", False),
        ("abcdefghijklm", False),
        (None, False),
    ],
)
def test_gtin_checksum(code: str | None, valid: bool) -> None:
    assert gtin_checksum_valid(code) is valid


def test_normalize_gtin_drops_invalid() -> None:
    assert normalize_gtin("4601234567893") == "4601234567893"
    assert normalize_gtin("4601234567890") is None
    assert normalize_gtin(" 4601 2345 67893 ") == "4601234567893"


def test_config_keys_from_title_only() -> None:
    keys = extract_config_keys(title="Фотоальбом 28×28, натуральная кожа, 60 листов")
    assert keys.product_type == "photo_album"
    assert keys.format == "28x28"
    assert keys.cover_material == "natural_leather"
    assert keys.volume_pages == 60
    assert keys.personalization == "none"


def test_explicit_attributes_win_over_title() -> None:
    keys = extract_config_keys(
        title="Фотоальбом А4",
        attributes={"format": "28x28", "volume_pages": 80, "personalization": "name_or_monogram"},
    )
    assert keys.format == "28x28"
    assert keys.volume_pages == 80
    assert keys.personalization == "name_or_monogram"


def test_resolve_reference_config_rc2() -> None:
    keys = ConfigKeys("photo_album", "A4", "natural_leather", 80, "none")
    assert resolve_reference_config(keys).id == "RC-2"


def test_rc1_and_rc2_differ_only_by_volume() -> None:
    """Проверка ловушки EVALUATION: 40 и 80 страниц — разные конфигурации."""
    rc1 = ConfigKeys("photo_album", "A4", "natural_leather", 40, "none")
    rc2 = ConfigKeys("photo_album", "A4", "natural_leather", 80, "none")
    assert resolve_reference_config(rc1).id == "RC-1"
    assert resolve_reference_config(rc2).id == "RC-2"


def test_rc5_without_volume_matches() -> None:
    """У RC-5 объём не входит в комплект — сравнение по остальным ключам."""
    keys = ConfigKeys("coin_album", "optima", "natural_leather", None, "name_or_monogram")
    assert resolve_reference_config(keys).id == "RC-5"


def test_incomplete_config_does_not_match() -> None:
    """Не все ключи извлечены — привязки к RC нет, иначе сравнивались бы разные комплектации."""
    keys = ConfigKeys("photo_album", "A4", "natural_leather", None, "none")
    assert resolve_reference_config(keys) is None


def test_reference_configs_count() -> None:
    assert [rc.id for rc in REFERENCE_CONFIGS] == ["RC-1", "RC-2", "RC-3", "RC-4", "RC-5"]
