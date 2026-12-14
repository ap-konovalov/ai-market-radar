"""Содержит общие правила для таблиц и полей базы данных."""

from enum import StrEnum

from sqlalchemy import JSON, Enum
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase


JsonType = JSON().with_variant(JSONB(), "postgresql")


def enum_type(enum_cls: type[StrEnum], length: int = 50) -> Enum:
    """Колонка-перечисление: VARCHAR + CHECK; в базе лежит значение, а не имя члена."""
    return Enum(
        enum_cls,
        native_enum=False,
        length=length,
        create_constraint=True,
        validate_strings=True,
        values_callable=lambda cls: [member.value for member in cls],
    )


class Base(DeclarativeBase):
    """Родитель всех ORM-моделей проекта; его metadata читает Alembic."""
