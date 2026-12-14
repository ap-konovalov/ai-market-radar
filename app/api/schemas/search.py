"""Ответы API для оценки качества поиска."""

from uuid import UUID

from pydantic import BaseModel, Field


class RetrievalEvalQuery(BaseModel):
    """Метрики одного эталонного запроса."""

    query_id: str
    query: str
    aspect: str
    recall: float
    precision: float
    reciprocal_rank: float
    hits_total: int
    relevant_found: int
    relevant_total: int


class RetrievalEvalResponse(BaseModel):
    """Макро-метрики выбранной части набора и значения по запросам."""

    project_id: UUID
    k: int = Field(ge=1, le=50)
    split: str
    queries: int
    recall: float
    precision: float
    mrr: float
    relevant_found: int
    relevant_total: int
    per_query: list[RetrievalEvalQuery]
