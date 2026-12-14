"""Находит частые темы в отзывах и подбирает подходящие цитаты."""

from __future__ import annotations

from typing import Any

from app.agents.nodes.common import safe_llm
from app.agents.schema import AnalystResult, AnalystSignal, Evidence, ToolCallRecord
from app.agents.state import AgentState
from app.agents.tools import run_tool
from app.core.tracing import NullTracer

PROBLEM_SHARE_THRESHOLD = 3.0
QUOTES_PER_SIGNAL = 2


QUERY_ASPECTS: tuple[tuple[str, str], ...] = (
    ("сроки изготовления задержали заказ", "production_time"),
    ("качество кожи и тиснения", "leather_quality"),
    ("упаковка повреждена при доставке", "packaging"),
    ("общение с мастером", "communication"),
)


def _signals(summary: dict[str, Any], quotes: list[dict[str, Any]]) -> list[AnalystSignal]:
    """Выбирает частые проблемы из отзывов и связывает их с подходящими цитатами."""
    signals: list[AnalystSignal] = []
    for item in summary.get("problems", []):
        if item["problem_share"] < PROBLEM_SHARE_THRESHOLD:
            continue
        aspect_quotes = [
            quote
            for quote in quotes
            if quote["aspects"] and item["aspect"] in quote["aspects"]
        ]
        evidence_ids = list(
            dict.fromkeys(
                [*item.get("evidence_ids", []), *(q["evidence_id"] for q in aspect_quotes)]
            )
        )[:QUOTES_PER_SIGNAL]
        note = (
            f"«{item['label']}»: {item['problems']} проблемных отзывов, "
            f"{item['problem_share']}% от выборки"
        )
        if aspect_quotes:
            note += ". Пример: " + " | ".join(quote["text"][:120] for quote in aspect_quotes[:2])
        signals.append(
            AnalystSignal(
                signal_type="review_problem",
                entity_id=item["aspect"],
                metric_name="problem_share",
                metric_value=item["problem_share"],
                note=note,
                evidence_ids=evidence_ids,
            )
        )
    return signals


def _rule_summary(signals: list[AnalystSignal], sample: dict[str, Any]) -> str:
    """Сводка без модели: аспекты и размер выборки рядом, без обобщений о «всех клиентах»."""
    total = sample.get("reviews_total", 0)
    if not signals:
        return f"Заметных проблем в отзывах нет (выборка {total})."
    base = "Проблемы по отзывам: " + "; ".join(signal.note for signal in signals[:3])
    return f"{base}. Выборка: {total} отзывов."


def customer_analyst(state: AgentState) -> dict:
    """Считает частые проблемы в отзывах и подбирает подтверждающие цитаты."""
    tracer = state.tracer or NullTracer()
    toolbox = state.toolbox
    if toolbox is None:
        return {"errors": ["customer_analyst: нет toolbox"]}
    budget = state.budget_or_default()
    errors: list[str] = []

    with tracer.node("customer_analyst", input={"project_id": state.project_id}) as span:
        calls: list[ToolCallRecord] = []
        evidence: dict[str, Evidence] = {}
        summary_result, call = run_tool(
            toolbox,
            "get_review_summary",
            {},
            budget=budget,
            node="customer_analyst",
            tracer=tracer,
        )
        calls.append(call)
        summary = summary_result.data if summary_result is not None else {}
        if summary_result is not None:
            for item in toolbox.collect(summary_result.evidence_ids):
                evidence[item.evidence_id] = item

        quotes: list[dict[str, Any]] = []
        queries = QUERY_ASPECTS
        if state.plan is not None and state.plan.review_queries:
            queries = tuple(
                (item["query"], item["aspect"]) for item in state.plan.review_queries
            ) + QUERY_ASPECTS
        for query, aspect in queries[:4]:
            found, search_call = run_tool(
                toolbox,
                "search_customer_reviews",
                {"query": query, "aspects": [aspect]},
                budget=budget,
                node="customer_analyst",
                tracer=tracer,
            )
            calls.append(search_call)
            if found is None:
                continue
            for item in toolbox.collect(found.evidence_ids):
                evidence[item.evidence_id] = item
            for hit, evidence_id in zip(found.data["hits"], found.evidence_ids, strict=False):
                quotes.append(
                    {
                        "evidence_id": evidence_id,
                        "text": hit["text"],
                        "source_url": hit["source_url"],
                        "date": hit["date"],
                        "aspects": hit["aspects"],
                    }
                )

        signals = _signals(summary, quotes)
        summary_text = _rule_summary(signals, summary.get("sample", {}))
        generated_by = "rule"

        if state.llm is not None and signals:
            data, error = safe_llm(
                state,
                "customer_analyst",
                "customer_analyst",
                {
                    "signals": [signal.model_dump() for signal in signals],
                    "sample": summary.get("sample", {}),
                    "caveat": summary.get("caveat", ""),
                },
                errors,
            )
            if data is not None and str(data.get("summary", "")).strip():
                summary_text = str(data["summary"])[:600]
                generated_by = "llm"
            elif error and "лимит" not in error and error not in errors:
                errors.append(error)

        output = AnalystResult(
            analyst="customer",
            signals=signals,
            tool_calls=calls,
            summary=summary_text,
            generated_by=generated_by,
        )
        span.update(
            output={"signals": len(signals), "quotes": len(quotes), "generated_by": generated_by}
        )
    return {
        "customer": output,
        "tool_log": calls,
        "evidence": evidence,
        "errors": errors,
    }
