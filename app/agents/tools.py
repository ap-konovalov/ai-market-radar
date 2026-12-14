"""Даёт этапам анализа безопасный доступ к данным выбранного проекта."""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session

from app.agents.schema import (
    BudgetExceeded,
    Evidence,
    PriceBenchmarkArgs,
    PriceHistoryArgs,
    ReviewSearchArgs,
    ReviewSummaryArgs,
    SourceEvidenceArgs,
    ToolCallRecord,
)
from app.analytics.benchmark import build_benchmark
from app.analytics.common import ensure_utc
from app.core.tracing import Tracer
from app.reviews.frequency import compute_issue_frequency
from app.storage.repositories import catalog as catalog_repo
from app.storage.repositories import reviews as reviews_repo


@dataclass
class ToolResult:
    """Что вернул инструмент: данные для узла и ссылки на доказательства."""

    data: dict[str, Any] = field(default_factory=dict)
    evidence_ids: list[str] = field(default_factory=list)


class ToolBudget:
    """Счётчики прогона: вызовы инструментов и прошедшее время. Лимиты — из состояния."""

    def __init__(
        self,
        max_tool_calls: int,
        max_calls: int = 0,
        deadline: float | None = None,
    ) -> None:
        """Задаёт пределы числа обращений к инструментам и языковой модели."""
        self.max_tool_calls = max_tool_calls
        self.tool_calls = 0
        self.llm_calls = 0
        self.max_calls = max_calls
        self._deadline = deadline or time.monotonic() + 10_000
        
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.node_metrics: list[dict[str, object]] = []
        self.prompt_versions: dict[str, str] = {}

    def next_tool(self) -> None:
        """Проверяет лимит и засчитывает одно обращение к инструменту."""
        if self.tool_calls >= self.max_tool_calls:
            raise BudgetExceeded(f"лимит вызовов инструментов исчерпан ({self.max_tool_calls})")
        if time.monotonic() > self._deadline:
            raise BudgetExceeded("лимит времени прогона исчерпан")
        self.tool_calls += 1

    def next_llm(self) -> None:
        """Проверяет лимит и засчитывает один запрос к языковой модели."""
        if self.llm_calls >= self.max_calls:
            raise BudgetExceeded(f"лимит вызовов LLM исчерпан ({self.max_calls})")
        if time.monotonic() > self._deadline:
            raise BudgetExceeded("лимит времени прогона исчерпан")
        self.llm_calls += 1

    def add_usage(self, prompt: int, completion: int) -> None:
        """Добавляет к общему расходу число слов, обработанных моделью."""
        self.prompt_tokens += max(prompt, 0)
        self.completion_tokens += max(completion, 0)

    def add_node_metric(
        self, name: str, duration_ms: float, *, llm_calls: int = 0, error: str = ""
    ) -> None:
        """Сохраняет время работы этапа и число его запросов к модели."""
        self.node_metrics.append(
            {
                "name": name,
                "duration_ms": round(duration_ms, 2),
                "llm_calls": llm_calls,
                "error": error[:200],
            }
        )


@dataclass
class ToolSpec:
    """Инструмент: имя, схема аргументов и реализация, уже знающая project_id."""

    name: str
    description: str
    args_model: type[BaseModel]
    handler: Callable[[BaseModel], ToolResult]

    def run(self, raw: dict[str, Any] | None, *, budget: ToolBudget | None = None) -> ToolResult:
        """Проверяет входные данные и выполняет нужную операцию."""
        if budget is not None:
            budget.next_tool()
        try:
            args = self.args_model.model_validate(raw or {})
        except ValidationError as exc:
            raise ValueError(f"аргументы инструмента {self.name}: {exc.errors()}") from exc
        return self.handler(args)


class Toolbox:
    """Набор инструментов одного проекта. Создаётся один раз на прогон графа."""

    def __init__(
        self,
        db: Session,
        project_id: uuid.UUID,
        *,
        now: datetime,
        ttl_days: int,
        min_competitor_offers: int,
        retriever=None,
    ) -> None:
        """Подготавливает инструменты для выбранного проекта."""
        self.db = db
        self.project_id = project_id
        self.now = now
        self.ttl_days = ttl_days
        self.min_competitor_offers = min_competitor_offers
        self.retriever = retriever
        self.specs: dict[str, ToolSpec] = self._build()
        self.evidence: dict[str, dict[str, Any]] = {}
        
        self.enable_rag = True

    def _build(self) -> dict[str, ToolSpec]:
        """Создаёт список действий, доступных этапам анализа."""
        handlers: list[ToolSpec] = [
            ToolSpec(
                name="get_price_benchmark",
                description="Индексы цен, покрытие и разрыв ассортимента проекта",
                args_model=PriceBenchmarkArgs,
                handler=self.price_benchmark,
            ),
            ToolSpec(
                name="get_price_history",
                description="История цен: изменения по карточкам проекта",
                args_model=PriceHistoryArgs,
                handler=self.price_history,
            ),
            ToolSpec(
                name="get_review_summary",
                description="Частота проблем и преимуществ по аспектам отзывов",
                args_model=ReviewSummaryArgs,
                handler=self.review_summary,
            ),
            ToolSpec(
                name="search_customer_reviews",
                description="Гибридный поиск по отзывам и описаниям проекта",
                args_model=ReviewSearchArgs,
                handler=self.search_reviews,
            ),
            ToolSpec(
                name="get_source_evidence",
                description="Развернуть доказательство по его id",
                args_model=SourceEvidenceArgs,
                handler=self.source_evidence,
            ),
        ]
        return {spec.name: spec for spec in handlers}

    def collect(self, evidence_ids: list[str]) -> list[Evidence]:
        """Находит подтверждения по их идентификаторам."""
        picked: list[Evidence] = []
        for evidence_id in evidence_ids:
            raw = self.evidence.get(evidence_id)
            if raw is None:
                continue
            picked.append(
                Evidence(
                    evidence_id=evidence_id,
                    evidence_type=raw.get("evidence_type", "offer_snapshot"),
                    source_url=raw.get("source_url", ""),
                    excerpt=raw.get("excerpt", ""),
                    captured_at=raw.get("captured_at"),
                )
            )
        return picked

    

    def price_benchmark(self, args: PriceBenchmarkArgs) -> ToolResult:
        """Возвращает сравнение цен, которое показывается на странице обзора."""
        offers = catalog_repo.latest_offers(self.db, self.project_id)
        history = catalog_repo.offer_history(self.db, self.project_id)
        payload = build_benchmark(
            project_id=self.project_id,
            offers=offers,
            history=history,
            now=self.now,
            ttl_days=self.ttl_days,
            min_competitor_offers=self.min_competitor_offers,
            history_days=args.history_days,
        )
        evidence_ids: list[str] = []
        for item in payload["price"]:
            for offer in [item["own_offer"], *item["competitor_offers"]]:
                raw_id = offer_raw_id(offer, item["product_key"])
                excerpt = (
                    f"{item['title']} — {offer['source_title']}: цена {offer['price']}; "
                    f"своя цена {item['own_price']} против медианы "
                    f"{item['median_competitor_price']} (индекс {item['index']}, "
                    f"{item['relation']})"
                )
                self._remember(
                    raw_id,
                    offer["source_url"],
                    excerpt,
                    captured_at=offer["captured_at"] or payload["generated_at"],
                )
                evidence_ids.append(raw_id)
        for item in payload["assortment"]["categories"] + payload["assortment"]["products"]:
            for example in item["examples"]:
                raw_id = f"gap:{item['kind']}:{item['key']}:{example['url']}"
                self._remember(
                    raw_id,
                    example["url"],
                    f"{item['label']}: «{example['title']}» у {example['source']}, "
                    f"цена {example['price']}",
                    evidence_type="assortment_gap",
                    captured_at=payload["generated_at"],
                )
                evidence_ids.append(raw_id)
        return ToolResult(data=payload, evidence_ids=evidence_ids)

    def price_history(self, args: PriceHistoryArgs) -> ToolResult:
        """Показывает, как менялась цена одного товара или товаров проекта."""
        offers = catalog_repo.latest_offers(self.db, self.project_id)
        listing = next(
            (item for item in offers if str(item.listing_id) == args.listing_id), None
        ) if args.listing_id else None
        if args.listing_id and listing is None:
            raise ValueError("карточка не принадлежит проекту")
        history = catalog_repo.offer_history(
            self.db,
            self.project_id,
            listing_id=listing.listing_id if listing else None,
        )
        payload = build_benchmark(
            project_id=self.project_id,
            offers=offers,
            history=history,
            now=self.now,
            ttl_days=self.ttl_days,
            min_competitor_offers=self.min_competitor_offers,
            history_days=None,
        )
        changes = [item for item in payload["history"] if item["changed"]][: args.limit]
        evidence_ids: list[str] = []
        for item in changes:
            raw_id = f"change:{item['listing_id']}"
            self._remember(
                raw_id, item["source_url"], item["title"], evidence_type="price_change"
            )
            evidence_ids.append(raw_id)
        return ToolResult(
            data={"changes": changes, "count": len(changes)}, evidence_ids=evidence_ids
        )

    def review_summary(self, args: ReviewSummaryArgs) -> ToolResult:
        """Возвращает частоту тем в отзывах и примеры фраз покупателей."""
        insights, reviews, synthetic = reviews_repo.review_evidence(self.db, self.project_id)
        report = compute_issue_frequency(insights=insights, reviews=reviews, synthetic=synthetic)
        evidence_ids: list[str] = []
        by_aspect: dict[str, list[str]] = {}
        problems_payload: list[dict[str, Any]] = []
        for item in report.problems[: args.max_aspects]:
            aspect_ids: list[str] = []
            for evidence in item.evidence[:3]:
                raw_id = f"review:{evidence.review_id}"
                self._remember(
                    raw_id,
                    evidence.source_url,
                    evidence.quote,
                    evidence_type="review",
                    captured_at=evidence.review_date,
                )
                aspect_ids.append(raw_id)
                evidence_ids.append(raw_id)
            by_aspect[item.aspect] = aspect_ids
            problems_payload.append(
                {
                    "aspect": item.aspect,
                    "label": item.label,
                    "problem_share": item.problem_share,
                    "mention_share": item.mention_share,
                    "problems": item.problems,
                    "strengths": item.strengths,
                    "evidence_ids": aspect_ids,
                }
            )
        for item in list(report.strengths)[:2]:
            for evidence in item.evidence[:1]:
                raw_id = f"review:{evidence.review_id}"
                self._remember(
                    raw_id,
                    evidence.source_url,
                    evidence.quote,
                    evidence_type="review",
                    captured_at=evidence.review_date,
                )
                evidence_ids.append(raw_id)
        return ToolResult(
            data={
                "sample": {
                    "reviews_total": report.sample.reviews_total,
                    "sources": report.sample.sources,
                    "date_from": report.sample.date_from,
                    "date_to": report.sample.date_to,
                    "synthetic": report.sample.synthetic,
                },
                "caveat": report.caveat,
                "problems": problems_payload,
                "strengths": [
                    {
                        "aspect": item.aspect,
                        "label": item.label,
                        "strengths": item.strengths,
                        "problem_share": item.problem_share,
                    }
                    for item in report.strengths[:2]
                ],
            },
            evidence_ids=list(dict.fromkeys(evidence_ids)),
        )

    def search_reviews(self, args: ReviewSearchArgs) -> ToolResult:
        """Ищет подходящие цитаты в отзывах и описаниях товаров."""
        if self.retriever is None:
            raise ValueError("поиск не подключён")
        from app.rag.schema import SearchFilters

        hits = self.retriever.search(
            args.query,
            SearchFilters(project_id=str(self.project_id), aspects=list(args.aspects)),
            limit=args.limit,
        )
        evidence_ids: list[str] = []
        items: list[dict[str, Any]] = []
        for hit in hits:
            if args.aspects and not set(args.aspects) & set(hit.aspects):
                continue
            raw_id = f"review:{hit.chunk_id}"
            self._remember(
                raw_id,
                hit.source_url,
                hit.text,
                evidence_type="review_quote",
                captured_at=hit.date,
            )
            evidence_ids.append(raw_id)
            items.append(
                {
                    "text": hit.text,
                    "source_url": hit.source_url,
                    "date": hit.date.isoformat(),
                    "score": round(float(hit.score), 6),
                    "aspects": list(hit.aspects),
                }
            )
        return ToolResult(data={"query": args.query, "hits": items}, evidence_ids=evidence_ids)

    def source_evidence(self, args: SourceEvidenceArgs) -> ToolResult:
        """Находит сайт, дату и фрагмент текста, подтверждающие вывод."""
        item = self.evidence.get(args.evidence_id)
        if item is None:
            canonical = _canonical_id(args.evidence_id)
            item = self.evidence.get(canonical)
        if item is None:
            raise ValueError("доказательство не найдено в этом прогоне")
        return ToolResult(data=item, evidence_ids=[args.evidence_id])

    

    def _remember(
        self,
        evidence_id: str,
        source_url: str,
        excerpt: str,
        *,
        evidence_type: str = "offer_snapshot",
        captured_at: Any = None,
    ) -> None:
        """Сохраняет подтверждение и не заменяет его при повторной записи."""
        if evidence_id in self.evidence:
            return
        moment = None
        if isinstance(captured_at, datetime):
            moment = ensure_utc(captured_at)
        elif captured_at is not None:
            moment = datetime.combine(captured_at, datetime.min.time(), tzinfo=UTC)
        self.evidence[evidence_id] = {
            "evidence_id": evidence_id,
            "evidence_type": evidence_type,
            "source_url": source_url or "",
            "excerpt": " ".join(str(excerpt).split())[:300],
            "captured_at": moment.isoformat() if moment else None,
        }


def _canonical_id(evidence_id: str) -> str:
    """Снимки в метриках цен и в инструментах имеют один UUID — приводим к строке."""
    return evidence_id.strip()


def offer_raw_id(offer: dict[str, Any], product_key: str) -> str:
    """Id доказательства по карточке предложения — один и тот же во всех инструментах.

    Ключ — адрес источника: он стабилен и по нему доказательство можно открыть. Цены в id нет,
    поэтому повторный прогон не создаёт новых доказательств.
    """
    return f"offer:{offer['source_url']}"


def run_tool(
    toolbox: Toolbox,
    name: str,
    arguments: dict[str, Any] | None,
    *,
    budget: ToolBudget,
    node: str = "",
    enable_rag: bool | None = None,
    tracer: Tracer | None = None,
) -> tuple[ToolResult | None, ToolCallRecord]:
    """Запускает инструмент и записывает его результат. Ошибка инструмента не останавливает весь анализ."""
    started = time.monotonic()
    span_cm = (
        tracer.tool(name, node, dict(arguments or {}))
        if tracer is not None and tracer.enabled
        else nullcontext(None)
    )
    with span_cm as span:
        result = _run_tool_inner(
            toolbox,
            name,
            arguments,
            budget=budget,
            node=node,
            enable_rag=enable_rag,
            started=started,
        )
        if span is not None:
            _describe_tool(span, name, result[0], result[1])
        return result


def _describe_tool(span: Any, name: str, result: ToolResult | None, record: ToolCallRecord) -> None:
    """Кратко записывает, сколько данных вернул инструмент и успешно ли он завершил работу."""
    output: dict[str, Any] = {"ok": record.ok, "duration_ms": record.duration_ms}
    if record.error:
        output["error"] = record.error
    if result is not None:
        output["keys"] = sorted(result.data.keys())[:8]
        output["evidence"] = len(result.evidence_ids)
        for key in ("price", "assortment", "coverage", "problems", "changes", "hits", "sample"):
            value = result.data.get(key)
            if isinstance(value, list):
                output[f"{key}_count"] = len(value)
    span.update(level="ERROR" if not record.ok else "DEFAULT", output=output)


def _run_tool_inner(
    toolbox: Toolbox,
    name: str,
    arguments: dict[str, Any] | None,
    *,
    budget: ToolBudget,
    node: str,
    enable_rag: bool | None,
    started: float,
) -> tuple[ToolResult | None, ToolCallRecord]:
    rag_on = toolbox.enable_rag if enable_rag is None else enable_rag
    if not rag_on and name == "search_customer_reviews":
        return None, ToolCallRecord(
            name=name,
            arguments=dict(arguments or {}),
            ok=False,
            error="RAG отключён в этом варианте прогона",
            duration_ms=0.0,
            node=node,
        )
    try:
        result = toolbox.specs[name].run(arguments, budget=budget)
    except BudgetExceeded:
        raise
    
    except Exception as exc:
        return None, ToolCallRecord(
            name=name,
            arguments=dict(arguments or {}),
            ok=False,
            error=str(exc)[:300],
            duration_ms=round((time.monotonic() - started) * 1000, 2),
            node=node,
        )
    return result, ToolCallRecord(
        name=name,
        arguments=dict(arguments or {}),
        ok=True,
        evidence_ids=list(result.evidence_ids),
        duration_ms=round((time.monotonic() - started) * 1000, 2),
        node=node,
    )
