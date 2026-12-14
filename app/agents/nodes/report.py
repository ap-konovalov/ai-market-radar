"""Собирает результаты анализа в итоговый отчёт."""

from __future__ import annotations

from datetime import UTC, datetime

from app.agents.schema import Recommendation, ResearchReport
from app.agents.state import AgentState
from app.core.tracing import NullTracer
from app.storage.models.enums import RecommendationStatus, ReviewStatus


def _reviewed(item: Recommendation) -> Recommendation:
    return item.model_copy(
        update={
            "status": RecommendationStatus.REVIEWED,
            "review_status": ReviewStatus.APPROVED,
        }
    )


def _rejected(item: Recommendation, fallback: list[str]) -> Recommendation:
    """Причины отказа — свои у каждой идеи; общий вердикт — только если своих нет."""
    return item.model_copy(
        update={
            "status": RecommendationStatus.DRAFT,
            "review_status": ReviewStatus.REJECTED,
            "review_reasons": list(item.review_reasons or fallback),
        }
    )


def report_generator(state: AgentState) -> dict:
    """Собирает отчёт: что проверили, что приняли и что отклонили с причиной."""
    tracer = state.tracer or NullTracer()
    budget = state.budget_or_default()
    with tracer.node("report_generator") as span:
        quality = state.data_quality
        if quality is not None and not quality.passed:
            status = "insufficient_data"
        else:
            status = "completed"
        report = ResearchReport(
            project_id=state.project_id,
            question=state.question,
            status=status,
            plan=state.plan or _empty_plan(),
            data_quality=quality,
            recommendations=[_reviewed(item) for item in state.recommendations],
            rejected=[_rejected(item, state.review_reasons) for item in state.rejected],
            evidence=dict(state.evidence),
            iterations=state.iteration,
            llm_calls=budget.llm_calls,
            tool_calls=budget.tool_calls,
            duration_ms=state.clock.elapsed_ms() if state.clock else 0,
            errors=list(dict.fromkeys(state.errors)),
            trace_url=state.tracer.trace_url() if state.tracer else None,
            generated_at=datetime.now(UTC),
            prompt_versions={
                meta["prompt"]: meta["prompt_version"]
                for meta in state.trace_meta
                if "prompt" in meta
            },
        )
        span.update(
            output={
                "status": status,
                "accepted": len(report.recommendations),
                "rejected": len(report.rejected),
            }
        )
    return {"report": report}


def _empty_plan():
    from app.agents.schema import PlannerDecision

    return PlannerDecision(
        need_prices=False, need_reviews=False, rationale="план не построен"
    )
