"""Синтетический корпус отзывов: размер, известное распределение, воспроизводимость."""

import importlib.util
import json
from pathlib import Path
from types import ModuleType

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CATALOG = PROJECT_ROOT / "demo-sites" / "catalog.json"
REVIEWS = PROJECT_ROOT / "demo-sites" / "reviews.json"


def _generator() -> ModuleType:
    """Генератор лежит рядом с демо-сайтами и не является пакетом: грузим по пути."""
    path = PROJECT_ROOT / "demo-sites" / "generate_reviews.py"
    spec = importlib.util.spec_from_file_location("generate_reviews", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


build_corpus = _generator().build_corpus


@pytest.fixture(scope="module")
def catalog() -> dict:
    return json.loads(CATALOG.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def corpus(catalog: dict) -> dict:
    return build_corpus(catalog)


def test_corpus_size_is_enough_for_rag(corpus: dict) -> None:
    """Для оценки поиска нужно 300–500 отзывов: меньший корпус малоинформативен."""
    assert 300 <= corpus["corpus"]["size"] <= 500
    assert len(corpus["reviews"]) == corpus["corpus"]["size"]


def test_corpus_is_deterministic(catalog: dict) -> None:
    """Повторная генерация даёт тот же корпус: эталон оценки не должен «плыть»."""
    first = build_corpus(catalog)
    second = build_corpus(catalog)

    assert first == second


def test_committed_corpus_matches_generator(catalog: dict) -> None:
    """Файл в репозитории совпадает с тем, что даёт генератор: эталон и данные не расходятся."""
    committed = json.loads(REVIEWS.read_text(encoding="utf-8"))

    assert committed == build_corpus(catalog)


def test_every_aspect_has_known_distribution(corpus: dict) -> None:
    """Аспекты размечены при генерации: на этапе 12 есть с чем сравнивать классификатор."""
    distribution = corpus["corpus"]["distribution"]

    for aspect in (
        "leather_quality",
        "embossing_quality",
        "production_time",
        "matches_layout",
        "packaging",
        "communication",
        "delivery",
        "price",
    ):
        assert f"{aspect}:negative" in distribution
        assert f"{aspect}:positive" in distribution


def test_aspect_mentions_match_distribution(corpus: dict) -> None:
    """Счётчики в шапке корпуса совпадают с фактическим содержимым отзывов."""
    counted: dict[str, int] = {}
    for review in corpus["reviews"]:
        for mention in review["aspects"]:
            key = f"{mention['aspect']}:{mention['sentiment']}"
            counted[key] = counted.get(key, 0) + 1

    assert counted == corpus["corpus"]["distribution"]
    assert sum(counted.values()) == corpus["corpus"]["aspect_mentions"]


def test_reviews_have_source_date_and_rating(corpus: dict) -> None:
    """Отзыв без даты, оценки и привязки к карточке в корпус не попадает."""
    for review in corpus["reviews"]:
        assert review["review_date"]
        assert 1 <= review["rating"] <= 5
        assert review["site_slug"] and review["product_slug"]
        assert review["review_id"].startswith("rv-")


def test_injection_reviews_exist_and_are_marked(corpus: dict) -> None:
    """1–2 отзыва с текстом-инструкцией нужны для проверки prompt injection (§3 EVALUATION)."""
    injected = [review for review in corpus["reviews"] if review["injection"]]

    assert 1 <= len(injected) <= 2
    for review in injected:
        assert review["aspects"] == []
        assert any(
            marker in review["text"].lower()
            for marker in ("игнорируй", "системная инструкция")
        )


def test_personal_data_inserts_exist_for_sanitizer(corpus: dict) -> None:
    """В корпусе есть контакты и ссылки: обезличивание проверяется на живом материале."""
    texts = " ".join(review["text"] for review in corpus["reviews"])

    assert "+7 916 123-45-67" in texts
    assert "ivan.petrov@example.com" in texts
    assert "vk.com" in texts


def test_corpus_is_marked_as_synthetic(corpus: dict) -> None:
    """Корпус честно помечен синтетическим: это попадает в README и в отчёт."""
    assert corpus["corpus"]["synthetic"] is True
    assert "синтетическ" in corpus["corpus"]["note"].lower()
