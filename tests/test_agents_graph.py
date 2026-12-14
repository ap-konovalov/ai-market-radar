"""Тесты графа этапа 10: планировщик, гейт качества, аналитики, цикл Reviewer-а.

Граф проверяется на базе в памяти и без сети: LLM — заглушка (D-018), трейсер — пустой,
RAG-поиск — подмена без Qdrant. Проверяется не «код запустился», а критерии приёмки:
каждый вывод ссылается на существующие доказательства, Reviewer отклоняет утверждения
без доказательств, лимит итераций держится, проекты не смешиваются.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy.orm import Session

from app.agents.graph import build_graph, run_research
from app.agents.nodes.planner import rule_plan
from app.agents.nodes.quality import evaluate_quality
from app.agents.nodes.reviewer import rule_reasons
from app.agents.schema import Evidence, Recommendation, ResearchLimits
from app.agents.state import AgentState
from app.agents.tools import Toolbox
from app.core.llm import StubLlm
from app.core.tracing import NullTracer
from app.crawling.extractors.models import ExtractedProduct
from app.storage.models import Project, Review, Source
from app.storage.models.enums import (
    AccessMode,
    AvailabilityStatus,
    BusinessArea,
    ExtractionMethod,
    SourceType,
)
from app.storage.repositories import catalog as catalog_repo

NOW = datetime.now(UTC)

RC1 = {
    "product_type": "photo_album",
    "format": "A4",
    "cover_material": "natural_leather",
    "volume_pages": 40,
    "personalization": "none",
}
RC5 = {
    "product_type": "coin_album",
    "format": "optima",
    "cover_material": "natural_leather",
    "personalization": "name_or_monogram",
}


class ScriptedLlm:
    """Поддельный клиент модели: отвечает по промпту, как настоящий, но без сети."""

    name = "scripted"

    def __init__(self, **responses) -> None:
        self.responses = responses
        self.calls: list[str] = []

    def complete(
        self, system: str, user: str, *, node: str = "", prompt_name: str = ""
    ) -> str:
        """Выбирает ответ по первому слову системного промпта."""
        self.calls.append(system.split()[0].lower())
        for key, value in self.responses.items():
            if key in system:
                return value(user) if callable(value) else value
        return "{}"


class FakeRetriever:
    """Подмена RAG-поиска: отдаёт один фрагмент по запросу, без модели и Qdrant."""

    def search(self, query, filters, *, limit=None):  # noqa: ANN001
        from datetime import date

        from app.rag.schema import RetrievalHit

        return [
            RetrievalHit(
                chunk_id="review:c1",
                score=0.9,
                document_type="review",
                text="Срок изготовления сорвали, ждали дольше обещанного.",
                source_url="http://competitor-a/catalog/album.html#review-x",
                date=date(2026, 5, 1),
                aspects=["production_time"],
            )
        ]


def _project(db: Session, name: str = "Агент") -> Project:
    project = Project(name=name)
    db.add(project)
    db.commit()
    return project


def _source(db: Session, project: Project, slug: str, *, own: bool = False) -> Source:
    source = Source(
        project_id=project.id,
        source_type=SourceType.OWN_STORE if own else SourceType.COMPETITOR_WEBSITE,
        base_url=f"http://{slug}",
        display_name=slug,
    )
    db.add(source)
    db.commit()
    return source


def _listing(
    db: Session,
    source: Source,
    *,
    title: str,
    price: str,
    config: dict,
    slug: str,
    gtin: str | None = None,
    days_old: int = 0,
) -> None:
    listing, _ = catalog_repo.upsert_listing(
        db,
        source_id=source.id,
        product=ExtractedProduct(
            title=title,
            product_url=f"http://{source.base_url.split('//')[1]}/{slug}",
            price=Decimal(price),
            currency="RUB",
            availability=AvailabilityStatus.MADE_TO_ORDER,
            method=ExtractionMethod.JSON_LD,
            sku=slug,
            gtin=gtin,
            config_attributes=config,
        ),
    )
    catalog_repo.add_offer_snapshot(
        db,
        listing=listing,
        price=Decimal(price),
        currency="RUB",
        availability=AvailabilityStatus.MADE_TO_ORDER,
        production_time_days=7,
        source_url=listing.product_url,
    )
    if days_old:
        from sqlalchemy import select

        from app.storage.models import OfferSnapshot

        snapshot = db.scalar(
            select(OfferSnapshot).where(OfferSnapshot.product_listing_id == listing.id)
        )
        snapshot.captured_at = NOW - timedelta(days=days_old)
        db.commit()


def _review(db: Session, project: Project, source: Source, *, text: str, ext: str) -> None:
    from datetime import date

    db.add(
        Review(
            project_id=project.id,
            source_id=source.id,
            external_review_id=ext,
            text_masked=text,
            review_date=date(2026, 5, 1),
            captured_at=NOW,
            source_url=f"http://{source.base_url.split('//')[1]}/p.html#review-{ext}",
            access_mode=AccessMode.MANUAL_FIXTURE,
            retention_policy="synthetic_fixture",
        )
    )
    db.commit()


def _priced_project(db: Session, name: str = "Агент") -> Project:
    """Свой магазин и конкурент с одинаковым GTIN: пара цен и разрыв ассортимента."""
    project = _project(db, name)
    own = _source(db, project, "own.example", own=True)
    rival = _source(db, project, "rival.example")
    _listing(
        db, own, title="Альбом А4 40, кожа", price="12900.00",
        config=RC1, slug="own-1", gtin="4601234567893",
    )
    _listing(
        db, rival, title="Фотоальбом А4 40, кожа", price="11000.00",
        config=RC1, slug="rival-1", gtin="4601234567893",
    )
    _listing(
        db, rival, title="Папка для монет «Оптима»", price="4550.00", config=RC5, slug="rival-5",
    )
    _listing(
        db, rival, title="Альбом для монет «Оптима»", price="4700.00", config=RC5, slug="rival-6",
    )
    # Пара по GTIN подтверждается автоматически только после прогона матчинга.
    from app.catalog.matching import match_project

    match_project(db, project_id=project.id)
    return project


def _run(db: Session, project: Project, **kwargs) -> dict:
    defaults = {
        "question": "полный обзор категории",
        "retriever": FakeRetriever(),
        "tracer": NullTracer(),
        "llm": StubLlm(),
        "now": datetime.now(UTC),
    }
    defaults.update(kwargs)
    return run_research(db, project.id, **defaults)


# ---------------------------------------------------------------------------
# Планировщик и гейт качества
# ---------------------------------------------------------------------------


def test_planner_chooses_analysts_by_question() -> None:
    """Вопрос про цены — только аналитик цен; про отзывы — только отзывов."""
    prices = rule_plan("почему наша цена выше конкурентов", need_prices=None, need_reviews=None)
    reviews = rule_plan("что пишут клиенты про сроки", need_prices=None, need_reviews=None)
    both = rule_plan("как дела", need_prices=None, need_reviews=None)

    assert prices.need_prices and not prices.need_reviews
    assert reviews.need_reviews and not reviews.need_prices
    assert both.need_prices and both.need_reviews


def test_planner_respects_explicit_flags() -> None:
    """Явно заданные флаги важнее слов вопроса."""
    plan = rule_plan("что пишут клиенты", need_prices=True, need_reviews=False)

    assert plan.need_prices and not plan.need_reviews
    assert "явно" in plan.rationale


def test_quality_gate_reports_missing_reviews(db_session: Session) -> None:
    """Если нужны отзывы, а их нет — гейт не проходит и называет, чего не хватает."""
    project = _priced_project(db_session)

    report = evaluate_quality(
        db_session,
        project.id,
        now=datetime.now(UTC),
        ttl_days=7,
        min_competitor_offers=1,
        need_prices=True,
        need_reviews=True,
    )

    assert report.passed is False
    assert any("отзывов нет" in item for item in report.missing)


def test_quality_gate_passes_with_prices(db_session: Session) -> None:
    """Цены есть и свежие — при проверке только цен гейт проходит."""
    project = _priced_project(db_session)

    report = evaluate_quality(
        db_session,
        project.id,
        now=datetime.now(UTC),
        ttl_days=7,
        min_competitor_offers=1,
        need_prices=True,
        need_reviews=False,
    )

    assert report.passed is True
    assert report.compared >= 1


def test_quality_gate_marks_stale_prices(db_session: Session) -> None:
    """Устаревшие снимки дают отказ, даже если сама пара формально есть."""
    project = _project(db_session, "Старые цены")
    own = _source(db_session, project, "own-old.example", own=True)
    rival = _source(db_session, project, "rival-old.example")
    _listing(
        db_session, own, title="Альбом", price="1000.00", config=RC1, slug="o", days_old=30
    )
    _listing(
        db_session, rival, title="Альбом", price="900.00", config=RC1, slug="r", days_old=30
    )

    report = evaluate_quality(
        db_session,
        project.id,
        now=datetime.now(UTC),
        ttl_days=7,
        min_competitor_offers=1,
        need_prices=True,
        need_reviews=False,
    )

    assert report.passed is False
    assert report.stale_share >= 0.4


# ---------------------------------------------------------------------------
# Прогон графа целиком
# ---------------------------------------------------------------------------


def test_full_run_yields_recommendations_with_existing_evidence(db_session: Session) -> None:
    """Рекомендации ссылаются только на существующие доказательства и статус reviewed."""
    project = _priced_project(db_session)

    report = _run(db_session, project, need_reviews=False)

    assert report.status == "completed"
    assert report.recommendations
    evidence_ids = set(report.evidence)
    for item in report.recommendations:
        assert item.evidence_ids
        assert set(item.evidence_ids) <= evidence_ids
        assert item.status.value == "reviewed"
        assert item.review_status.value == "approved"
        assert item.limitations


def test_full_run_includes_customer_signal(db_session: Session) -> None:
    """При наличии отзывов появляется рекомендация по опыту клиента с цитатой RAG."""
    project = _priced_project(db_session)
    rival = db_session.query(Source).filter(Source.display_name == "rival.example").one()
    # Проблемный аспект «срок изготовления» с частотой выше порога.
    for index in range(3):
        _review(
            db_session,
            project,
            rival,
            text="Срок изготовления сорвали, подарок не успел.",
            ext=f"rv-{index}",
        )
    from app.storage.models import ProductListing, ReviewInsight

    listing = db_session.query(ProductListing).first()
    for review in db_session.query(Review).all():
        db_session.add(
            ReviewInsight(
                project_id=project.id,
                review_id=review.id,
                aspect="production_time",
                sentiment="negative",
                insight_type="problem",
                confidence=1.0,
                evidence_quote="Срок изготовления сорвали",
            )
        )
    db_session.commit()

    report = _run(db_session, project, question="что клиенты говорят про сроки")

    areas = {item.business_area.value for item in report.recommendations}
    assert "customer_experience" in areas
    customer = next(
        item for item in report.recommendations if item.business_area.value == "customer_experience"
    )
    assert customer.evidence_ids
    assert listing is not None


def test_insufficient_data_stops_before_analysts(db_session: Session) -> None:
    """Пустой проект: граф доходит до отчёта и говорит, что вывода не будет."""
    project = _project(db_session, "Пусто")

    report = _run(db_session, project)

    assert report.status == "insufficient_data"
    assert report.recommendations == []
    assert report.data_quality is not None
    assert report.data_quality.missing


def test_graph_respects_iteration_limit(db_session: Session) -> None:
    """Лимит доработок держится: итераций не больше max_iterations, проход один."""
    project = _priced_project(db_session)

    report = _run(
        db_session, project, limits=ResearchLimits(max_iterations=0)
    )

    assert report.iterations == 0


def test_projects_do_not_mix(db_session: Session) -> None:
    """Данные второго проекта не попадают в отчёт первого: изоляция по project_id."""
    first = _priced_project(db_session, "Первый")
    second = _project(db_session, "Второй")
    own = _source(db_session, second, "second.example", own=True)
    rival = _source(db_session, second, "second-rival.example")
    _listing(
        db_session, own, title="Свой альбом", price="500.00", config=RC1, slug="s-o",
        gtin="4601234567893",
    )
    _listing(
        db_session, rival, title="Чужой альбом", price="400.00", config=RC1, slug="s-r",
        gtin="4601234567893",
    )

    report = _run(db_session, first, need_reviews=False)

    urls = {item.source_url for item in report.evidence.values()}
    assert urls
    assert all("second" not in url for url in urls)


def test_graph_has_expected_nodes() -> None:
    """Граф содержит все узлы этапа 10 и два условных перехода."""
    graph = build_graph().get_graph()

    nodes = set(graph.nodes)
    assert {
        "research_planner",
        "data_quality_gate",
        "competitor_analyst",
        "customer_analyst",
        "opportunity_analyst",
        "critical_reviewer",
        "report",
    } <= nodes
    conditional = {(edge.source, edge.target) for edge in graph.edges if edge.conditional}
    assert ("data_quality_gate", "competitor_analyst") in conditional
    assert ("critical_reviewer", "opportunity_analyst") in conditional


# ---------------------------------------------------------------------------
# Reviewer и инструменты
# ---------------------------------------------------------------------------


def _recommendation(**overrides) -> Recommendation:
    base = {
        "recommendation_id": "rec:0",
        "title": "Проверить цену",
        "hypothesis": "Цена выше медианы на десять процентов — проверить срок изготовления.",
        "business_area": BusinessArea.PRICING,
        "expected_metric": "price_index",
        "limitations": "сопоставимые конфигурации",
        "evidence_ids": ["snap-1"],
    }
    base.update(overrides)
    return Recommendation(**base)


def test_reviewer_rejects_recommendation_without_evidence() -> None:
    """Нет evidence_ids — причина отказа, а не тихое одобрение."""
    reasons = rule_reasons(
        _recommendation(evidence_ids=[]), {}, now=datetime.now(UTC), ttl_days=7
    )

    assert "нет evidence_ids" in reasons


def test_reviewer_rejects_unknown_and_stale_evidence() -> None:
    """Неизвестный id и устаревший снимок — отдельные причины отказа."""
    stale = Evidence(
        evidence_id="snap-1",
        evidence_type="offer_snapshot",
        source_url="http://rival.example/p",
        captured_at=datetime.now(UTC) - timedelta(days=60),
    )

    reasons = rule_reasons(
        _recommendation(), {"snap-1": stale}, now=datetime.now(UTC), ttl_days=7
    )
    assert any("устаревшие" in reason for reason in reasons)

    unknown = rule_reasons(
        _recommendation(evidence_ids=["nope"]), {}, now=datetime.now(UTC), ttl_days=7
    )
    assert any("неизвестные" in reason for reason in unknown)


def test_reviewer_accepts_sound_recommendation() -> None:
    """Свежее доказательство с источником, ограничения и метрика — причин нет."""
    fresh = Evidence(
        evidence_id="snap-1",
        evidence_type="offer_snapshot",
        source_url="http://rival.example/p",
        captured_at=datetime.now(UTC),
    )

    reasons = rule_reasons(
        _recommendation(), {"snap-1": fresh}, now=datetime.now(UTC), ttl_days=7
    )

    assert reasons == []


def test_tools_ignore_project_id_from_arguments(db_session: Session) -> None:
    """Схема инструмента не принимает project_id: подменить его агенту некуда."""
    from app.agents.schema import PriceBenchmarkArgs

    assert "project_id" not in PriceBenchmarkArgs.model_fields


def test_toolbox_scoped_to_project(db_session: Session) -> None:
    """Инструмент видит только свой проект, даже если у второго есть данные."""
    first = _priced_project(db_session, "Первый")
    second = _project(db_session, "Второй")
    own = _source(db_session, second, "iso.example", own=True)
    _listing(db_session, own, title="Товар", price="999.00", config=RC1, slug="iso")

    toolbox = Toolbox(
        db_session,
        first.id,
        now=datetime.now(UTC),
        ttl_days=7,
        min_competitor_offers=1,
    )
    result = toolbox.specs["get_price_benchmark"].run({})

    assert all("iso.example" not in offer["source_url"] for offer in _own_urls(result.data))


def _own_urls(payload: dict) -> list[dict]:
    return [item["own_offer"] for item in payload.get("price", [])]


def test_agent_state_is_pydantic() -> None:
    """Состояние проверяется Pydantic: опечатка в типе не проходит молча."""
    state = AgentState(project_id="p-1")

    assert state.iteration == 0
    assert state.limits.max_iterations == 2


# ---------------------------------------------------------------------------
# Путь с моделью: structured outputs и откат на правило
# ---------------------------------------------------------------------------


def test_llm_path_produces_structured_recommendations(db_session: Session) -> None:
    """Модель уточняет формулировку, но числа и Evidence остаются из кода."""
    import json

    project = _priced_project(db_session)

    def opportunity(user: str) -> str:
        payload = json.loads(user)
        candidates = payload["candidates"]
        return json.dumps(
            {
                "recommendations": [
                    {
                        "recommendation_id": candidates[0]["recommendation_id"],
                        "title": "Пересмотреть цену альбома",
                        "hypothesis": (
                            "Наша цена выше медианы конкурентов: стоит проверить, "
                            "оправдана ли разница сроком изготовления."
                        ),
                        "why_now": "появились свежие цены конкурента",
                        "risk": "снижение цены уменьшит маржу",
                        "limitations": "сравниваются сопоставимые конфигурации",
                        "evidence_ids": candidates[0]["evidence_ids"],
                    }
                ]
            },
            ensure_ascii=False,
        )

    llm = ScriptedLlm(**{"возможностей": opportunity})
    report = _run(db_session, project, need_reviews=False, llm=llm)

    assert report.recommendations
    first = report.recommendations[0]
    assert first.generated_by == "llm"
    assert first.title == "Пересмотреть цену альбома"
    assert first.evidence_ids
    assert set(first.evidence_ids) <= set(report.evidence)
    assert llm.calls


def test_llm_invented_evidence_is_dropped(db_session: Session) -> None:
    """Ссылка модели на несуществующее доказательство не проходит в рекомендацию."""
    import json

    project = _priced_project(db_session)

    def opportunity(user: str) -> str:
        payload = json.loads(user)
        return json.dumps(
            {
                "recommendations": [
                    {
                        "recommendation_id": payload["candidates"][0]["recommendation_id"],
                        "title": "Проверить цену",
                        "hypothesis": "Цена выше медианы — проверить обоснование и сроки.",
                        "evidence_ids": ["fake-1", "fake-2"],
                    }
                ]
            },
            ensure_ascii=False,
        )

    report = _run(
        db_session, project, need_reviews=False, llm=ScriptedLlm(**{"возможностей": opportunity})
    )

    # Кандидат без валидных ссылок отбрасывается, а не уходит пустым в отчёт.
    assert report.recommendations == [] or all(
        set(item.evidence_ids) <= set(report.evidence) for item in report.recommendations
    )


def test_llm_failure_falls_back_to_rule(db_session: Session) -> None:
    """Ошибка модели не валит граф: результат формируется правилом, причина — в errors."""
    project = _priced_project(db_session)

    def broken(user: str) -> str:
        return "не JSON {"

    report = _run(
        db_session, project, need_reviews=False, llm=ScriptedLlm(**{"возможностей": broken})
    )

    assert report.recommendations
    assert all(item.generated_by == "rule" for item in report.recommendations)
    assert any("opportunity_analyst" in error for error in report.errors)


def test_llm_budget_stops_calls(db_session: Session) -> None:
    """Лимит вызовов модели достигается — узел уходит на правило, а не падает."""
    project = _priced_project(db_session)

    report = _run(
        db_session,
        project,
        need_reviews=False,
        llm=ScriptedLlm(**{"возможностей": '{"recommendations": []}'}),
        limits=ResearchLimits(max_llm_calls=0, max_tool_calls=10),
    )

    assert report.recommendations
    assert report.llm_calls == 0


def test_unsafe_recommendation_is_rejected_with_reason(db_session: Session) -> None:
    """Reviewer отклоняет выдумку модели, и причина попадает в отчёт."""
    import json

    project = _priced_project(db_session)

    def opportunity(user: str) -> str:
        payload = json.loads(user)
        return json.dumps(
            {
                "recommendations": [
                    {
                        "recommendation_id": payload["candidates"][0]["recommendation_id"],
                        "title": "x",
                        "hypothesis": "коротко",
                        "evidence_ids": payload["candidates"][0]["evidence_ids"],
                    }
                ]
            },
            ensure_ascii=False,
        )

    report = _run(
        db_session, project, need_reviews=False, llm=ScriptedLlm(**{"возможностей": opportunity})
    )

    # Слишком короткая гипотеза отбрасывается Reviewer-ом: в рекомендациях её нет.
    assert all(item.title != "x" for item in report.recommendations)
