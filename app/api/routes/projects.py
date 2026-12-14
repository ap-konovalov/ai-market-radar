"""Создаёт, показывает и обновляет проекты и сведения о магазине."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from app.api.schemas.project import (
    BusinessProfileIn,
    BusinessProfileRead,
    ProjectCreate,
    ProjectRead,
    ProjectUpdate,
)
from app.storage.db import get_db
from app.storage.models import BusinessProfile, Project
from app.storage.repositories import projects as repo

router = APIRouter(prefix="/api/v1/projects", tags=["projects"])


def _get_project_or_404(db: Session, project_id: uuid.UUID) -> Project:
    """Общая проверка для всех вложенных маршрутов."""
    project = repo.get_project(db, project_id)
    if project is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "проект не найден")
    return project


@router.post("", response_model=ProjectRead, status_code=status.HTTP_201_CREATED)
def create_project(payload: ProjectCreate, db: Session = Depends(get_db)) -> Project:
    """Создаёт проект — первый шаг онбординга."""
    return repo.create_project(db, values=payload.model_dump())


@router.get("", response_model=list[ProjectRead])
def list_projects(db: Session = Depends(get_db)) -> list[Project]:
    """Список проектов: нужен интерфейсу, чтобы выбрать текущий."""
    return repo.list_projects(db)


@router.get("/{project_id}", response_model=ProjectRead)
def get_project(project_id: uuid.UUID, db: Session = Depends(get_db)) -> Project:
    """Один проект по id."""
    return _get_project_or_404(db, project_id)


@router.patch("/{project_id}", response_model=ProjectRead)
def update_project(
    project_id: uuid.UUID, payload: ProjectUpdate, db: Session = Depends(get_db)
) -> Project:
    """Частичное обновление: меняются только переданные поля."""
    project = _get_project_or_404(db, project_id)
    return repo.update_project(db, project, changes=payload.model_dump(exclude_unset=True))


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(project_id: uuid.UUID, db: Session = Depends(get_db)) -> Response:
    """Удаляет проект и все его данные."""
    project = _get_project_or_404(db, project_id)
    repo.delete_project(db, project)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{project_id}/business-profile",
    response_model=BusinessProfileRead,
    status_code=status.HTTP_201_CREATED,
)
def upsert_business_profile(
    project_id: uuid.UUID,
    payload: BusinessProfileIn,
    response: Response,
    db: Session = Depends(get_db),
) -> BusinessProfile:
    """Создаёт анкету бизнеса или заменяет её поля; повторный вызов — 200 вместо 201."""
    _get_project_or_404(db, project_id)
    profile, created = repo.upsert_profile(db, project_id, values=payload.model_dump())
    if not created:
        response.status_code = status.HTTP_200_OK
    return profile


@router.get("/{project_id}/business-profile", response_model=BusinessProfileRead)
def get_business_profile(
    project_id: uuid.UUID, db: Session = Depends(get_db)
) -> BusinessProfile:
    """Анкета проекта; 404, если онбординг не пройден."""
    _get_project_or_404(db, project_id)
    profile = repo.get_profile(db, project_id)
    if profile is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "бизнес-профиль не заполнен")
    return profile
