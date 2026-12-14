"""Создаёт индекс текстов проекта для последующего поиска."""

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.schemas.indexing import IndexRequest, IndexResponse
from app.api.schemas.search import RetrievalEvalResponse
from app.rag import service
from app.rag.dependencies import get_search_context
from app.storage.db import get_db
from app.storage.repositories import projects as projects_repo

router = APIRouter(prefix="/api/v1/projects/{project_id}/search", tags=["Индекс текстов"])


@router.post("/index", response_model=IndexResponse)
def rebuild_index(
    project_id: uuid.UUID,
    request: IndexRequest,
    db: Session = Depends(get_db),
    context=Depends(get_search_context),
) -> IndexResponse:
    """Индексирует отзывы и описания, чтобы агент находил цитаты с источниками."""
    if projects_repo.get_project(db, project_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "проект не найден")

    summary = service.index_project(
        db,
        project_id,
        settings=context.settings,
        embedder=context.embedder,
        index=context.index,
        recreate=request.recreate,
    )
    return IndexResponse(
        project_id=project_id,
        total=summary.total,
        reviews=summary.reviews,
        products=summary.products,
        by_type=summary.by_type,
        embedder=getattr(context.embedder, "name", "unknown"),
    )


@router.get("/evaluation", response_model=RetrievalEvalResponse)
def evaluate_search(
    project_id: uuid.UUID,
    split: Literal["development", "holdout", "all"] = Query(default="holdout"),
    k: int = Query(default=10, ge=1, le=50),
    db: Session = Depends(get_db),
    context=Depends(get_search_context),
) -> RetrievalEvalResponse:
    """Считает Recall@K, Precision@K и MRR по эталонному набору retrieval."""
    if projects_repo.get_project(db, project_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "проект не найден")
    try:
        metrics = service.evaluate_project(
            project_id,
            context.retriever,
            split=split,
            k=k,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
    return RetrievalEvalResponse.model_validate(
        {"project_id": str(project_id), **metrics.model_dump()}
    )
