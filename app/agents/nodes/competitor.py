"""Сравнивает цены и ассортимент конкурентов."""

from __future__ import annotations

from typing import Any

from app.agents.nodes.common import safe_llm
from app.agents.schema import AnalystResult, AnalystSignal, Evidence, ToolCallRecord
from app.agents.state import AgentState
from app.agents.tools import offer_raw_id, run_tool
from app.core.tracing import NullTracer

ABOVE_THRESHOLD = 2.0
BELOW_THRESHOLD = -2.0


def _signals(benchmark: dict[str, Any], history: dict[str, Any]) -> list[AnalystSignal]:
    """Переводит числа в сигналы: позиция цены, разрыв ассортимента, изменение цены."""
    signals: list[AnalystSignal] = []
    price_rows = benchmark.get("price", [])
    above = [item for item in price_rows if item["index"] - 100 >= ABOVE_THRESHOLD]
    below = [item for item in price_rows if item["index"] - 100 <= BELOW_THRESHOLD]
    worst_above = max(above, key=lambda item: item["index"], default=None)
    worst_below = min(below, key=lambda item: item["index"], default=None)
    for item in (worst_above, worst_below):
        if item is None:
            continue
        signals.append(
            AnalystSignal(
                signal_type="price_gap",
                entity_id=item["product_key"],
                metric_name="price_index",
                metric_value=item["index"],
                note=(
                    f"«{item['title']}»: своя цена {item['own_price']} против медианы "
                    f"{item['median_competitor_price']} ({item['position']}, {item['relation']})"
                ),
                evidence_ids=[
                    offer_raw_id(offer, item["product_key"])
                    for offer in [item["own_offer"], *item["competitor_offers"]]
                ],
                single_source=bool(item["single_source"]),
            )
        )
    for item in benchmark.get("assortment", {}).get("categories", [])[:2]:
        signals.append(
            AnalystSignal(
                signal_type="assortment_gap",
                entity_id=item["key"],
                metric_name="competitors_with_category",
                metric_value=item["competitor_count"],
                note=(
                    f"подкатегория «{item['label']}» есть у {item['competitor_count']} конкурентов"
                    + (
                        f", цены {item['min_price']}–{item['max_price']}"
                        if item["min_price"]
                        else ""
                    )
                ),
            )
        )
    coverage = benchmark.get("coverage", {})
    if coverage:
        signals.append(
            AnalystSignal(
                signal_type="coverage",
                metric_name="coverage_rate",
                metric_value=coverage["rate"],
                note=(
                    f"покрытие сравнимыми конкурентами: {coverage['covered']} из "
                    f"{coverage['own_total']} ({coverage['rate']}%)"
                ),
            )
        )
    changes = history.get("changes", [])
    if changes:
        top = changes[0]
        signals.append(
            AnalystSignal(
                signal_type="price_change",
                entity_id=top["listing_id"],
                metric_name="net_change",
                metric_value=top["net_change"],
                note=f"«{top['title']}»: цена изменилась на {top['net_change']}",
            )
        )
    return signals


def _rule_summary(signals: list[AnalystSignal]) -> str:
    """Сводка без модели: результат должен быть понятен и без ключа."""
    if not signals:
        return "Ценовых сигналов нет: сопоставимых пар не найдено."
    return "; ".join(item.note for item in signals[:4]) + "."


def competitor_analyst(state: AgentState) -> dict:
    """Работает с ценами и ассортиментом через инструменты и считает сигналы кодом."""
    tracer = state.tracer or NullTracer()
    toolbox = state.toolbox
    if toolbox is None:
        return {"errors": ["competitor_analyst: нет toolbox"]}
    budget = state.budget_or_default()
    errors: list[str] = []

    with tracer.node("competitor_analyst", input={"project_id": state.project_id}) as span:
        calls: list[ToolCallRecord] = []
        result, call = run_tool(
            toolbox,
            "get_price_benchmark",
            {},
            budget=budget,
            node="competitor_analyst",
            tracer=tracer,
        )
        calls.append(call)
        benchmark = result.data if result is not None else {}
        history: dict[str, Any] = {}
        if result is not None:
            history_result, history_call = run_tool(
                toolbox,
                "get_price_history",
                {"limit": 5},
                budget=budget,
                node="competitor_analyst",
                tracer=tracer,
            )
            calls.append(history_call)
            history = history_result.data if history_result is not None else {}

        evidence: dict[str, Evidence] = {}
        if result is not None:
            for item in toolbox.collect(result.evidence_ids):
                evidence[item.evidence_id] = item

        signals = _signals(benchmark, history)
        summary = _rule_summary(signals)
        generated_by = "rule"

        if state.llm is not None and signals:
            data, error = safe_llm(
                state,
                "competitor_analyst",
                "competitor_analyst",
                {
                    "signals": [signal.model_dump() for signal in signals],
                    "caveats": {
                        "comparable_note": benchmark.get("settings", {}).get(
                            "comparable_note", ""
                        ),
                        "assortment_caveat": benchmark.get("settings", {}).get(
                            "assortment_caveat", ""
                        ),
                    },
                },
                errors,
            )
            if data is not None and str(data.get("summary", "")).strip():
                summary = str(data["summary"])[:600]
                generated_by = "llm"
            elif error and "лимит" not in error and error not in errors:
                errors.append(error)

        output = AnalystResult(
            analyst="competitor",
            signals=signals,
            tool_calls=calls,
            summary=summary,
            generated_by=generated_by,
        )
        span.update(
            output={"signals": len(signals), "generated_by": generated_by, "tool_calls": len(calls)}
        )
    return {
        "competitor": output,
        "tool_log": calls,
        "evidence": evidence,
        "errors": errors,
    }
