"""Читает и изменяет проекты и сведения о магазинах."""

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.storage.models import BusinessProfile, Project

PROFILE_FIELDS = (
    "business_name",
    "store_url",
    "country",
    "language",
    "currency",
    "business_description",
    "target_audience",
    "categories_of_interest",
    "business_goals",
)


def create_project(db: Session, *, values: dict[str, Any]) -> Project:
    """Создаёт проект и возвращает сохранённый объект с id и created_at."""
    project = Project(**values)
    db.add(project)
    db.commit()
    db.refresh(project)
    return project


def get_project(db: Session, project_id: uuid.UUID) -> Project | None:
    """Ищет проект по id; None вместо исключения — решение принимает роутер."""
    return db.get(Project, project_id)


def list_projects(db: Session) -> list[Project]:
    """Все проекты, старые сверху."""
    return list(db.scalars(select(Project).order_by(Project.created_at)).all())


def update_project(db: Session, project: Project, *, changes: dict[str, Any]) -> Project:
    """Применяет только переданные поля; None означает «не менять»."""
    for field, value in changes.items():
        setattr(project, field, value)
    db.commit()
    db.refresh(project)
    return project


def delete_project(db: Session, project: Project) -> None:
    """Удаляет проект; дочерние записи уходят каскадом."""
    db.delete(project)
    db.commit()


def get_profile(db: Session, project_id: uuid.UUID) -> BusinessProfile | None:
    """Профиль проекта или None, если анкета ещё не заполнена."""
    return db.scalar(select(BusinessProfile).where(BusinessProfile.project_id == project_id))


def upsert_profile(
    db: Session, project_id: uuid.UUID, *, values: dict[str, Any]
) -> tuple[BusinessProfile, bool]:
    """Создаёт анкету или обновляет существующую. Второй элемент — «была ли она раньше»."""
    profile = get_profile(db, project_id)
    created = profile is None
    if profile is None:
        profile = BusinessProfile(project_id=project_id, **values)
        db.add(profile)
    else:
        for field in PROFILE_FIELDS:
            setattr(profile, field, values[field])
    db.commit()
    db.refresh(profile)
    return profile, created
