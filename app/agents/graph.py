"""Запускает этапы анализа по порядку и собирает их результаты."""

from __future__ import annotations

import time
import uuid
from datetime import UTC, datetime
from typing import Any

from langgraph.graph import END, START, StateGraph

from app.agents.nodes.competitor import competitor_analyst
from app.agents.nodes.customer import customer_analyst
from app.agents.nodes.opportunity import market_opportunity_analyst
from app.agents.nodes.planner import research_planner, rule_plan
from app.agents.nodes.quality import data_quality_gate
from app.agents.nodes.report import report_generator
from app.agents.nodes.reviewer import critical_reviewer
from app.agents.schema import ModelUsage, NodeMetric, ResearchLimits, ResearchReport
from app.agents.state import AgentState, Clock
from app.agents.tools import Toolbox, ToolBudget
from app.core.llm import LlmClient
from app.core.tracing import Tracer
from app.storage.models.enums import RecommendationStatus


MAX_REVIEW_ITERATIONS = ResearchLimits().max_iterations


def _after_gate(state: AgentState) -> Any:
    """Проверяет, можно ли запускать аналитиков. Если данных не хватает, сразу готовит отчёт."""
    quality = state.data_quality
    if quality is None or not quality.passed:
        return "report"
    plan = state.plan
    branches: list[str] = []
    if plan is not None and plan.need_prices:
        branches.append("competitor_analyst")
    if plan is not None and plan.need_reviews:
        branches.append("customer_analyst")
    if not branches:
        return "report"
    return branches


def _review_loop(state: AgentState) -> str:
    """Решает, нужно ли повторно проверить рекомендации или завершить анализ."""
    return "opportunity" if state.candidates else "report"


def _accept_all(state: AgentState) -> dict:
    """Принимает все рекомендации без проверки для сравнения вариантов."""
    accepted = [
        item.model_copy(update={"status": RecommendationStatus.REVIEWED})
        for item in state.candidates
    ]
    return {"recommendations": [*state.recommendations, *accepted], "candidates": []}


def _timed(fn):
    """Запускает этап анализа и записывает его время работы и число запросов к модели."""

    def wrapper(state: AgentState):
        started = time.monotonic()
        budget = state.budget_or_default()
        before = budget.llm_calls
        error = ""
        try:
            return fn(state)
        except Exception as exc:  # noqa: BLE001
            error = str(exc)[:200]
            raise
        finally:
            budget.add_node_metric(
                fn.__name__,
                (time.monotonic() - started) * 1000,
                llm_calls=budget.llm_calls - before,
                error=error,
            )

    wrapper.__name__ = getattr(fn, "__name__", "node")
    return wrapper


def build_graph(*, enable_reviewer: bool = True) -> Any:
    """Собирает этапы анализа, запускает аналитиков параллельно и ограничивает число повторных проверок."""
    graph = StateGraph(AgentState)
    graph.add_node("research_planner", _timed(research_planner))
    graph.add_node("data_quality_gate", _timed(data_quality_gate))
    graph.add_node("competitor_analyst", _timed(competitor_analyst))
    graph.add_node("customer_analyst", _timed(customer_analyst))
    graph.add_node("opportunity_analyst", _timed(market_opportunity_analyst))
    graph.add_node("report", _timed(report_generator))

    graph.add_edge(START, "research_planner")
    graph.add_edge("research_planner", "data_quality_gate")
    
    graph.add_conditional_edges(
        "data_quality_gate",
        _after_gate,
        ["competitor_analyst", "customer_analyst", "report"],
    )
    graph.add_edge("competitor_analyst", "opportunity_analyst")
    graph.add_edge("customer_analyst", "opportunity_analyst")
    if not enable_reviewer:
        graph.add_node("accept_all", _timed(_accept_all))
        graph.add_edge("opportunity_analyst", "accept_all")
        graph.add_edge("accept_all", "report")
        graph.add_edge("report", END)
        return graph.compile()

    graph.add_node("critical_reviewer", _timed(critical_reviewer))
    graph.add_edge("opportunity_analyst", "critical_reviewer")
    graph.add_conditional_edges(
        "critical_reviewer",
        _review_loop,
        {"opportunity": "opportunity_analyst", "report": "report"},
    )
    graph.add_edge("report", END)
    return graph.compile()


def run_research(
    db,
    project_id: uuid.UUID,
    *,
    question: str = "полный обзор категории",
    need_prices: bool | None = None,
    need_reviews: bool | None = None,
    limits: ResearchLimits | None = None,
    retriever=None,
    tracer: Tracer,
    llm: LlmClient,
    now: datetime | None = None,
    ttl_days: int = 7,
    min_competitor_offers: int = 1,
    variant: str = "full",
    model_config: dict[str, Any] | None = None,
) -> ResearchReport:
    """Один прогон: инструменты на этом проекте, граф, отчёт. Возвращает отчёт, а не состояние."""
    limits = limits or ResearchLimits()
    moment = now or datetime.now(UTC)
    clock = Clock()
    budget = ToolBudget(
        max_tool_calls=limits.max_tool_calls,
        max_calls=limits.max_llm_calls,
        deadline=_deadline(limits.max_seconds),
    )
    toolbox = Toolbox(
        db,
        project_id,
        now=moment,
        ttl_days=ttl_days,
        min_competitor_offers=min_competitor_offers,
        retriever=retriever,
    )
    toolbox.enable_rag = variant != "no_rag"
    initial = AgentState(
        project_id=str(project_id),
        question=question,
        limits=limits,
        plan=rule_plan(question, need_prices=need_prices, need_reviews=need_reviews),
        tracer=tracer,
        llm=llm,
        toolbox=toolbox,
        budget=budget,
        clock=clock,
    )
    try:
        with tracer.run(
            "research-run",
            metadata={
                "project_id": str(project_id),
                "question": question,
                "stage": 12,
                "variant": variant,
            },
        ) as run_span:
            final = build_graph(enable_reviewer=variant != "no_reviewer").invoke(initial)
            report = final["report"]
            run_span.update(
                output={
                    "status": report.status,
                    "accepted": len(report.recommendations),
                    "rejected": len(report.rejected),
                    "llm_calls": budget.llm_calls,
                    "tool_calls": budget.tool_calls,
                    "prompt_tokens": budget.prompt_tokens,
                    "completion_tokens": budget.completion_tokens,
                }
            )
    finally:
        tracer.flush()
    if report.trace_url is None:
        report = report.model_copy(update={"trace_url": tracer.trace_url()})
    return _finalize(
        report,
        state=final,
        budget=budget,
        variant=variant,
        model_config=model_config or _model_config(llm),
    )


def _model_config(llm: LlmClient) -> dict[str, Any]:
    """Какая модель отвечала: имя провайдера и модели — часть результата прогона."""
    return {"provider": getattr(llm, "name", "unknown"), "model": getattr(llm, "model", "")}


def _finalize(
    report: ResearchReport,
    *,
    state: dict[str, Any],
    budget: ToolBudget,
    variant: str,
    model_config: dict[str, Any],
) -> ResearchReport:
    """Дописывает наблюдаемость этапа 12 в отчёт, не трогая рекомендации и доказательства.

    Версии промптов — из `trace_meta` (их заполняет `call_json` в момент вызова); токены —
    из накопленных счётчиков провайдера; замеры узлов — из бюджета. Всё читается из уже
    собранного во время прогона, отдельного прохода по данным нет.
    """
    versions = sorted(
        {meta["prompt"]: meta["prompt_version"] for meta in state.get("trace_meta", [])}.items()
    )
    prompt_versions = {**budget.prompt_versions, **dict(versions)}
    usage = ModelUsage(
        llm_calls=budget.llm_calls,
        tool_calls=budget.tool_calls,
        prompt_tokens=budget.prompt_tokens,
        completion_tokens=budget.completion_tokens,
        total_tokens=budget.prompt_tokens + budget.completion_tokens,
        prompt_versions=prompt_versions,
        model_settings=model_config,
        errors=list(dict.fromkeys(state.get("errors", []))),
    )
    metrics = [NodeMetric(**item) for item in budget.node_metrics]
    return report.model_copy(
        update={
            "prompt_versions": prompt_versions,
            "model_settings": model_config,
            "usage": usage,
            "node_metrics": metrics,
            "variant": variant,
        }
    )


def _deadline(max_seconds: float) -> float:
    """Монотонный дедлайн прогона: по нему ограничиваются вызовы инструментов и модели."""
    import time

    return time.monotonic() + max_seconds
