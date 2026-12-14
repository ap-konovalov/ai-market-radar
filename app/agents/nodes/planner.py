"""Решает, какие части анализа нужны для вопроса пользователя."""

from __future__ import annotations

from app.agents.schema import PlannerDecision
from app.agents.state import AgentState
from app.core.tracing import NullTracer

PRICE_WORDS = (
    "цен", "дорог", "дешев", "стоим", "прайс", "price", "индекс", "медиан", "сравн",
)
REVIEW_WORDS = (
    "отзыв", "покупател", "клиент", "жалоб", "качеств", "срок", "доставк", "упаковк",
    "общени", "сервис", "review",
)



DEFAULT_REVIEW_QUERIES = (
    {"query": "сроки изготовления задержали заказ", "aspect": "production_time"},
    {"query": "качество кожи и тиснения", "aspect": "leather_quality"},
    {"query": "упаковка повреждена при доставке", "aspect": "packaging"},
    {"query": "общение с мастером", "aspect": "communication"},
)


def rule_plan(
    question: str, *, need_prices: bool | None, need_reviews: bool | None
) -> PlannerDecision:
    """План: заданный флаг решает за себя, не заданный — по словам вопроса.

    Частичный выбор не превращается в «оба выключены»: если пользователь сказал
    «только цены» (`need_reviews=False`), цены всё равно подключаются.
    """
    text = question.lower()
    word_prices = any(word in text for word in PRICE_WORDS)
    word_reviews = any(word in text for word in REVIEW_WORDS)
    if not word_prices and not word_reviews:
        word_prices = word_reviews = True

    prices = word_prices if need_prices is None else need_prices
    reviews = word_reviews if need_reviews is None else need_reviews

    if need_prices is not None or need_reviews is not None:
        rationale = "часть аналитиков задана явно в запросе"
    elif not (any(word in text for word in PRICE_WORDS + REVIEW_WORDS)):
        rationale = "вопрос не про цены и не про отзывы — берём полный обзор категории"
    else:
        parts = []
        if prices:
            parts.append("цены и ассортимент")
        if reviews:
            parts.append("отзывы покупателей")
        rationale = "нужны " + " и ".join(parts)
    return PlannerDecision(
        need_prices=prices,
        need_reviews=reviews,
        rationale=rationale,
        review_queries=list(DEFAULT_REVIEW_QUERIES) if reviews else [],
    )


def research_planner(state: AgentState) -> dict:
    """План прогона: аналитики и причины. Модель — только если правилу не хватает слов."""
    tracer = state.tracer or NullTracer()
    with tracer.node("research_planner", input={"question": state.question}) as span:
        plan = state.plan or rule_plan(
            state.question, need_prices=None, need_reviews=None
        )
        span.update(output={"need_prices": plan.need_prices, "need_reviews": plan.need_reviews})
        return {"plan": plan}
