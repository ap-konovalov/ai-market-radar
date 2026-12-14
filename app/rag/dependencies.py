"""Подготавливает службы поиска для веб-запросов."""

from fastapi import Depends

from app.core.config import Settings, get_settings
from app.rag import service


def get_search_context(settings: Settings = Depends(get_settings)):
    """Создаёт контекст поиска для агента и сводного отчёта."""
    return service.build_context(settings)
