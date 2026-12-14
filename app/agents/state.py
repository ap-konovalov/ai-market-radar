"""Хранит данные, собранные во время одного анализа."""

from __future__ import annotations

import time
from datetime import datetime
from operator import add
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field

from app.agents.schema import (
    AnalystResult,
    DataQualitySummary,
    Evidence,
    NodeMetric,
    PlannerDecision,
    Recommendation,
    ResearchLimits,
    ResearchReport,
    ToolCallRecord,
)
from app.agents.tools import ToolBudget


def merge_evidence(left: dict[str, Evidence], right: dict[str, Evidence]) -> dict[str, Evidence]:
    """Слияние доказательств из параллельных веток: первое значение по id побеждает."""
    merged = dict(left or {})
    for key, value in (right or {}).items():
        merged.setdefault(key, value)
    return merged


class Clock:
    """Часы прогона: момент старта и прошедшие миллисекунды. В тестах подменяются."""

    def __init__(self) -> None:
        """Запускает таймер."""
        self.started = time.monotonic()
        self.started_at = datetime.now()

    def elapsed_ms(self) -> int:
        """Возвращает время работы в миллисекундах."""
        return int((time.monotonic() - self.started) * 1000)


class AgentState(BaseModel):
    """Полное состояние одного прогона исследования."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    project_id: str
    project_name: str = ""
    question: str = "полный обзор категории"
    limits: ResearchLimits = Field(default_factory=ResearchLimits)

    plan: PlannerDecision | None = None
    data_quality: DataQualitySummary | None = None

    competitor: AnalystResult | None = None
    customer: AnalystResult | None = None

    candidates: list[Recommendation] = Field(default_factory=list)
    recommendations: list[Recommendation] = Field(default_factory=list)
    rejected: list[Recommendation] = Field(default_factory=list)
    report: ResearchReport | None = None

    evidence: Annotated[dict[str, Evidence], merge_evidence] = Field(default_factory=dict)
    iteration: int = 0
    review_reasons: list[str] = Field(default_factory=list)
    review_history: Annotated[list[list[str]], add] = Field(default_factory=list)
    tool_log: Annotated[list[ToolCallRecord], add] = Field(default_factory=list)
    errors: Annotated[list[str], add] = Field(default_factory=list)
    node_metrics: Annotated[list[NodeMetric], add] = Field(default_factory=list)
    trace_meta: Annotated[list[dict], add] = Field(default_factory=list)

    
    
    tracer: Any = Field(default=None, exclude=True)
    llm: Any = Field(default=None, exclude=True)
    toolbox: Any = Field(default=None, exclude=True)
    budget: Any = Field(default=None, exclude=True)
    clock: Any = Field(default=None, exclude=True)

    def budget_or_default(self) -> ToolBudget:
        """Возвращает счётчик ограничений прогона или создаёт его, если он ещё не задан."""
        if self.budget is None:
            self.budget = ToolBudget(self.limits.max_tool_calls)
        return self.budget
