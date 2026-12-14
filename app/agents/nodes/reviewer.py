"""Проверяет идеи и убирает те, для которых не хватает оснований."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.agents.nodes.common import safe_llm
from app.agents.schema import Evidence, Recommendation, ReviewItem
from app.agents.state import AgentState
from app.core.tracing import NullTracer

PRICE_EVIDENCE = {"offer_snapshot", "price_change", "assortment_gap"}
MIN_HYPOTHESIS_LEN = 30


def _hosts(evidence: list[Evidence]) -> set[str]:
    return {item.host for item in evidence if item.source_url}


def rule_reasons(
    recommendation: Recommendation,
    evidence: dict[str, Evidence],
    *,
    now: datetime,
    ttl_days: int,
) -> list[str]:
    """Проверки кодом. Каждая причина привязана к конкретному нарушению, а не «плохо»."""
    reasons: list[str] = []
    if not recommendation.evidence_ids:
        reasons.append("нет evidence_ids")
    known = [evidence[eid] for eid in recommendation.evidence_ids if eid in evidence]
    unknown = [eid for eid in recommendation.evidence_ids if eid not in evidence]
    if unknown:
        reasons.append(f"неизвестные evidence_ids: {', '.join(unknown[:3])}")
    if not known:
        reasons.append("ни одно доказательство не подтверждено")
    cutoff = now - timedelta(days=ttl_days)
    stale = [
        item.evidence_id
        for item in known
        if item.evidence_type in PRICE_EVIDENCE
        and item.captured_at is not None
        and item.captured_at < cutoff
    ]
    if stale:
        reasons.append(f"устаревшие доказательства: {', '.join(stale[:3])}")
    if any(not item.source_url for item in known):
        reasons.append("у доказательства нет источника: проверить нельзя")
    if not recommendation.limitations.strip():
        reasons.append("не указаны ограничения")
    if not recommendation.expected_metric.strip():
        reasons.append("не задана измеримая метрика")
    if len(recommendation.hypothesis) < MIN_HYPOTHESIS_LEN:
        reasons.append("гипотеза слишком общая: нет проверяемого утверждения")
    if recommendation.confidence_level == "high" and len(_hosts(known)) < 2:
        reasons.append("уверенность high при одном источнике доказательств")
    return reasons


def _llm_reasons(state: AgentState, item: Recommendation, errors: list[str]) -> list[str]:
    """Смысловая проверка моделью: альтернативные объяснения и чрезмерные обобщения."""
    payload = {
        "recommendation": item.model_dump(mode="json"),
        "evidence": [
            {
                "evidence_id": state.evidence[eid].evidence_id,
                "excerpt": state.evidence[eid].excerpt,
                "source_url": state.evidence[eid].source_url,
            }
            for eid in item.evidence_ids
            if eid in state.evidence
        ],
    }
    data, error = safe_llm(state, "critical_reviewer", "reviewer", payload, errors)
    if data is None:
        if error and "лимит" not in error and error not in errors:
            errors.append(error)
        return []
    reasons = [str(reason)[:200] for reason in data.get("reasons", []) if str(reason).strip()]
    if data.get("approved") is True:
        reasons = []
    return reasons


def critical_reviewer(state: AgentState) -> dict:
    """Возвращает вердикты; при замечаниях и остатке итераций отправляет кандидатов назад."""
    tracer = state.tracer or NullTracer()
    now = datetime.now(UTC)
    ttl_days = state.toolbox.ttl_days if state.toolbox else 7
    limits = state.limits
    errors: list[str] = []

    with tracer.node(
        "critical_reviewer",
        input={"candidates": len(state.candidates), "iteration": state.iteration},
    ) as span:
        verdicts: list[ReviewItem] = []
        for candidate in state.candidates:
            reasons = rule_reasons(candidate, state.evidence, now=now, ttl_days=ttl_days)
            llm_notes = (
                _llm_reasons(state, candidate, errors)
                if not reasons and state.llm is not None
                else []
            )
            verdicts.append(
                ReviewItem(
                    recommendation_id=candidate.recommendation_id,
                    approved=not reasons and not llm_notes,
                    rule_reasons=reasons,
                    llm_reasons=llm_notes,
                )
            )

        by_id = {item.recommendation_id: item for item in state.candidates}
        approved = [by_id[v.recommendation_id] for v in verdicts if v.approved]
        rejected = [
            by_id[v.recommendation_id].model_copy(update={"review_reasons": list(v.reasons)})
            for v in verdicts
            if not v.approved
        ]
        merged: list[str] = []
        for verdict in verdicts:
            merged.extend(verdict.reasons)

        
        loop = bool(rejected) and state.iteration < limits.max_iterations
        span.update(
            output={
                "approved": len(approved),
                "rejected": len(rejected),
                "loop": loop,
                "reasons": merged[:5],
            }
        )

        updates: dict = {
            "recommendations": [*state.recommendations, *approved],
            "review_reasons": merged,
            "errors": errors,
        }
        if loop:
            updates["candidates"] = rejected
            updates["iteration"] = state.iteration + 1
        else:
            updates["candidates"] = []
            updates["rejected"] = [*state.rejected, *rejected]
    return updates
