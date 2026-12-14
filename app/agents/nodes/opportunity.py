"""Собирает сведения о ценах и отзывах в идеи для бизнеса."""

from __future__ import annotations

import hashlib

from app.agents.nodes.common import safe_llm
from app.agents.schema import AnalystSignal, Confidence, Evidence, Recommendation
from app.agents.state import AgentState
from app.core.tracing import NullTracer
from app.storage.models.enums import BusinessArea


def _rid(index: int) -> str:
    """Стабильный id рекомендации внутри прогона: по нему работает Human Approval."""
    return f"rec:{index}"


def _confidence(signal: AnalystSignal, evidence: list[Evidence]) -> Confidence:
    """Уровень уверенности — из качества данных, числа источников и свежести."""
    hosts = {item.host for item in evidence if item.source_url}
    quality = min((item.data_quality_score for item in evidence), default=0.0)
    fresh = all(item.captured_at is not None for item in evidence)
    
    capped = signal.signal_type == "review_problem" or signal.single_source

    if len(hosts) >= 2 and fresh and quality >= 0.8 and not capped:
        return "high"
    if hosts and fresh:
        return "medium"
    return "low"


def _evidence_for(state: AgentState, signal: AnalystSignal) -> list[Evidence]:
    return [state.evidence[eid] for eid in signal.evidence_ids if eid in state.evidence]


def _label(note: str, fallback: str) -> str:
    """Название из заметки сигнала: текст в кавычках-ёлочках, иначе исходный ключ."""
    if "«" in note and "»" in note:
        return note.split("«", 1)[1].split("»", 1)[0]
    return fallback


def _price_candidate(state: AgentState, signal: AnalystSignal, index: int) -> Recommendation | None:
    evidence = _evidence_for(state, signal)
    if not evidence:
        return None
    above = float(signal.metric_value) > 100
    entity = signal.entity_id or ""
    return Recommendation(
        recommendation_id=_rid(index),
        title=(
            f"Цена {'выше' if above else 'ниже'} медианы "
            f"на {abs(float(signal.metric_value) - 100):.1f}%"
        ),
        hypothesis=(
            f"{signal.note}. Проверить, оправдана ли разница сроком изготовления, "
            "комплектацией или набором услуг, и выбрать: удерживать цену или скорректировать."
        ),
        business_area=BusinessArea.PRICING,
        why_now="есть свежие цены обеих сторон по сопоставленной паре",
        supporting_signals=[f"price_gap:{entity}"],
        evidence_ids=list(signal.evidence_ids),
        expected_metric="price_index",
        expected_direction="down" if above else "up",
        effort_estimate="low",
        risk=(
            "снижение цены без роста объёма уменьшит маржу; сравнение идёт по сопоставимой "
            "конфигурации"
        ),
        confidence_level=_confidence(signal, evidence),
        limitations="сравниваются сопоставимые конфигурации, не идентичные изделия",
        generated_by="rule",
    )


def _assortment_candidate(
    state: AgentState, signal: AnalystSignal, index: int
) -> Recommendation | None:
    evidence = _evidence_for(state, signal)
    if not evidence:
        return None
    label = _label(signal.note, signal.entity_id or "без подкатегории")
    return Recommendation(
        recommendation_id=_rid(index),
        title=f"Проверить подкатегорию: {label}",
        hypothesis=(
            f"{signal.note}. Отсутствие у нас не доказывает спрос, но объясняет, что часть "
            "запросов покупателя уходит конкурентам; стоит проверить издержки на запуск."
        ),
        business_area=BusinessArea.ASSORTMENT,
        why_now="позиция есть у нескольких конкурентов, значит рынок ею пользуется",
        supporting_signals=[f"assortment_gap:{signal.entity_id}"],
        evidence_ids=list(signal.evidence_ids),
        expected_metric="sku_count",
        expected_direction="up",
        effort_estimate="medium",
        risk="возможна закупка и производство под слабый спрос — проверять на малом объёме",
        confidence_level=_confidence(signal, evidence),
        limitations="разрыв ассортимента — сигнал, а не доказанная рыночная возможность",
        generated_by="rule",
    )


def _review_candidate(
    state: AgentState, signal: AnalystSignal, index: int
) -> Recommendation | None:
    evidence = _evidence_for(state, signal)
    if not evidence:
        return None
    label = _label(signal.note, "")
    
    measured = (
        f"Измерение: {signal.metric_value}% отзывов выборки, посчитано кодом по всем "
        "собранным отзывам. Цитаты в доказательствах — примеры, а не полная выборка."
    )
    return Recommendation(
        recommendation_id=_rid(index),
        title=f"Снизить проблему покупателей: {label}".strip()[:120],
        hypothesis=(
            f"{measured} {signal.note}. Стоит проверить, какая часть отзывов связана с "
            "обещаниями на странице товара, и сузить их, чтобы ожидание совпало с результатом."
        ),
        business_area=BusinessArea.CUSTOMER_EXPERIENCE,
        why_now="повторяющаяся проблема в отзывах — дешёвый и понятный рычаг",
        supporting_signals=[
            f"review_problem:{signal.entity_id}",
            f"measured_share:{signal.metric_value}",
        ],
        evidence_ids=list(signal.evidence_ids),
        expected_metric="problem_share",
        expected_direction="down",
        effort_estimate="low",
        risk="правка текста может не убрать проблему, если её причина — сам срок изготовления",
        confidence_level=_confidence(signal, evidence),
        limitations=(
            "доля посчитана по собранным отзывам, а не по всем покупателям; "
            "цитаты — примеры к измерению"
        ),
        generated_by="rule",
    )


BUILDERS = {
    "price_gap": _price_candidate,
    "assortment_gap": _assortment_candidate,
    "review_problem": _review_candidate,
}


def _signal_rank(signal: AnalystSignal) -> tuple[int, float]:
    """Порядок важности: цена, затем разрыв, затем отзывы; внутри — по величине отклонения."""
    order = {"price_gap": 0, "assortment_gap": 1, "review_problem": 2}
    magnitude = (
        abs(float(signal.metric_value) - 100)
        if signal.metric_name == "price_index"
        else float(signal.metric_value)
    )
    return order.get(signal.signal_type, 3), -magnitude


def _rule_candidates(state: AgentState) -> list[Recommendation]:
    """Создаёт идеи на основе собранных данных и убирает те, которым нечем подтвердиться."""
    signals: list[AnalystSignal] = []
    for result in (state.competitor, state.customer):
        if result is not None:
            signals.extend(result.signals)
    signals.sort(key=_signal_rank)
    candidates: list[Recommendation] = []
    for signal in signals:
        builder = BUILDERS.get(signal.signal_type)
        if builder is None:
            continue
        candidate = builder(state, signal, len(candidates))
        if candidate is not None:
            candidates.append(candidate)
        if len(candidates) >= state.limits.max_recommendations:
            break
    return candidates


def _fingerprint(recommendation: Recommendation) -> str:
    """Отпечаток идеи: по нему отброшенное не возвращается на следующей итерации."""
    return hashlib.sha1(recommendation.title.encode("utf-8")).hexdigest()[:12]


def _llm_refine(
    state: AgentState, candidates: list[Recommendation], errors: list[str]
) -> list[Recommendation] | None:
    """Просит модель улучшить формулировки, не меняя числа и источники."""
    payload = {
        "candidates": [
            {
                "recommendation_id": item.recommendation_id,
                "title": item.title,
                "hypothesis": item.hypothesis,
                "business_area": item.business_area.value,
                "evidence_ids": item.evidence_ids,
                "limitations": item.limitations,
            }
            for item in candidates
        ],
        "evidence": [
            {
                "evidence_id": item.evidence_id,
                "excerpt": item.excerpt,
                "source_url": item.source_url,
            }
            for item in state.evidence.values()
        ],
        "review_reasons": state.review_reasons,
    }
    data, error = safe_llm(state, "opportunity_analyst", "opportunity", payload, errors)
    if data is None:
        if error and "лимит" not in error and error not in errors:
            errors.append(error)
        return None
    returned = {item.get("recommendation_id"): item for item in data.get("recommendations", [])}
    refined: list[Recommendation] = []
    for candidate in candidates:
        text = returned.get(candidate.recommendation_id)
        if not text:
            refined.append(candidate)
            continue
        evidence_ids = [
            eid
            for eid in text.get("evidence_ids", candidate.evidence_ids)
            if eid in state.evidence
        ]
        if not evidence_ids:
            continue
        refined.append(
            candidate.model_copy(
                update={
                    "title": str(text.get("title", candidate.title))[:120],
                    "hypothesis": " ".join(
                        str(text.get("hypothesis", candidate.hypothesis)).split()
                    ),
                    "why_now": " ".join(str(text.get("why_now", candidate.why_now)).split()),
                    "risk": " ".join(str(text.get("risk", candidate.risk)).split()),
                    "limitations": " ".join(
                        str(text.get("limitations", candidate.limitations)).split()
                    ),
                    "evidence_ids": evidence_ids,
                    "generated_by": "llm",
                }
            )
        )
    return refined


def market_opportunity_analyst(state: AgentState) -> dict:
    """Создаёт идеи для бизнеса и дорабатывает их по замечаниям проверяющего этапа."""
    tracer = state.tracer or NullTracer()
    errors: list[str] = []
    with tracer.node(
        "opportunity_analyst",
        input={"iteration": state.iteration, "candidates": len(state.candidates)},
    ) as span:
        if state.iteration > 0 and state.candidates:
            dropped = {_fingerprint(item) for item in state.rejected}
            base = [item for item in state.candidates if _fingerprint(item) not in dropped]
        else:
            base = _rule_candidates(state)

        if state.llm is not None and base:
            refined = _llm_refine(state, base, errors)
            if refined is not None:
                base = refined

        if not base:
            errors.append("opportunity_analyst: нет кандидатов с доказательствами")
        span.update(output={"candidates": [item.recommendation_id for item in base]})
    return {"candidates": base, "errors": errors}
