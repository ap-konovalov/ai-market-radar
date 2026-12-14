"""Граф исследования (этап 10) на заранее посчитанных метриках: без базы, сети и LLM.

Этот тест описывает поведение графа в его простейшем виде: на вход уже готовые числа и
словарь доказательств, на выходе — гипотеза с вердиктом. Такой прогон нужен, чтобы отдельно
проверить Reviewer и правило построения гипотезы, не поднимая базу.
"""

from __future__ import annotations

from datetime import UTC, datetime

from app.agents.nodes.opportunity import _price_candidate
from app.agents.nodes.reviewer import rule_reasons
from app.agents.schema import AnalystSignal, Evidence
from app.core.tracing import NullTracer

METRIC = {
    "product_key": "4601234567890",
    "own_price": "12900.00",
    "median_competitor_price": "11900.00",
    "index": 108.4,
    "evidence_ids": ["snap-1"],
    "own_production_time_days": 7,
    "competitor_production_time_days": [14],
}


class _State:
    """Минимальное состояние для детерминированного правила: только доказательства и лимиты."""

    def __init__(self, evidence: dict[str, Evidence]) -> None:
        from app.agents.schema import ResearchLimits

        self.evidence = evidence
        self.limits = ResearchLimits()


def _signal(metric: dict) -> AnalystSignal:
    return AnalystSignal(
        signal_type="price_gap",
        entity_id=metric["product_key"],
        metric_name="price_index",
        metric_value=metric["index"],
        note=(
            f"«Товар {metric['product_key']}»: своя цена {metric['own_price']} против медианы "
            f"{metric['median_competitor_price']} (above_median, exact)"
        ),
        evidence_ids=list(metric["evidence_ids"]),
    )


def _evidence(evidence_id: str) -> Evidence:
    return Evidence(
        evidence_id=evidence_id,
        evidence_type="offer_snapshot",
        source_url="http://example/p/1",
        captured_at=datetime.now(UTC),
    )


def test_hypothesis_cites_existing_evidence_and_is_approved() -> None:
    """Гипотеза ссылается на доказательство — Reviewer принимает."""
    state = _State({"snap-1": _evidence("snap-1")})
    candidate = _price_candidate(state, _signal(METRIC), 0)

    assert candidate is not None
    assert candidate.evidence_ids == ["snap-1"]
    assert rule_reasons(
        candidate, state.evidence, now=datetime.now(UTC), ttl_days=7
    ) == []


def test_hypothesis_with_unknown_evidence_is_rejected() -> None:
    """Ссылка на несуществующий снимок — отказ с причиной."""
    state = _State({})
    candidate = _price_candidate(state, _signal(METRIC), 0)

    assert candidate is None  # без единого известного доказательства кандидат не создаётся
    reasons = rule_reasons(
        _signal_to_candidate(METRIC), {}, now=datetime.now(UTC), ttl_days=7
    )
    assert any("неизвестные evidence_ids" in reason for reason in reasons)


def test_empty_metrics_give_no_candidate_not_exception() -> None:
    """Нет сигналов — нет кандидата: правило не придумывает товар, которого нет."""
    state = _State({})
    assert _price_candidate(state, _signal({**METRIC, "evidence_ids": []}), 0) is None


def test_largest_deviation_is_chosen() -> None:
    """Правило берёт самое заметное отклонение: индекс 150 важнее 101."""
    from app.agents.nodes.opportunity import _rule_candidates

    class _S:
        def __init__(self) -> None:
            from app.agents.schema import ResearchLimits

            self.evidence = {"snap-1": _evidence("snap-1"), "snap-2": _evidence("snap-2")}
            self.limits = ResearchLimits()
            self.competitor = _Analyst(
                [
                    _signal(
                        {
                            **METRIC,
                            "product_key": "111",
                            "index": 101.0,
                            "evidence_ids": ["snap-1"],
                        }
                    ),
                    _signal(
                        {
                            **METRIC,
                            "product_key": "222",
                            "index": 150.0,
                            "evidence_ids": ["snap-2"],
                        }
                    ),
                ]
            )
            self.customer = None

    candidates = _rule_candidates(_S())

    assert candidates[0].evidence_ids == ["snap-2"]
    assert "50.0" in candidates[0].title


def test_no_trace_url_without_langfuse_keys() -> None:
    """Без ключей Langfuse трейсер выключен: ссылки на трейс нет."""
    tracer = NullTracer()

    assert tracer.trace_url() is None
    assert tracer.enabled is False


def _signal_to_candidate(metric: dict):
    """Кандидат с неизвестным id — для проверки причины отказа Reviewer-а."""
    from app.agents.schema import Recommendation
    from app.storage.models.enums import BusinessArea

    return Recommendation(
        recommendation_id="rec:x",
        title="Проверить цену",
        hypothesis="Цена выше медианы — проверить, оправдана ли разница сроком изготовления.",
        business_area=BusinessArea.PRICING,
        expected_metric="price_index",
        limitations="сопоставимые конфигурации",
        evidence_ids=list(metric["evidence_ids"]),
    )


class _Analyst:
    def __init__(self, signals) -> None:
        self.signals = signals
