"""Записывает ход анализа, чтобы можно было увидеть его этапы и результаты."""

from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager, nullcontext
from typing import Any, Protocol

from app.core.config import Settings, get_settings
from app.core.logging import get_logger

log = get_logger("core.tracing")


class Tracer(Protocol):
    """Определяет, как записывать ход анализа и работу отдельных этапов."""

    enabled: bool
    trace_id: str | None

    def run(
        self, name: str, metadata: dict[str, Any] | None = None
    ) -> AbstractContextManager[Any]:
        """Начинает запись одного запуска анализа."""
        ...

    def node(self, name: str, input: Any = None) -> AbstractContextManager[Any]:
        """Начинает запись работы одного этапа анализа."""
        ...

    def tool(
        self, name: str, node: str, arguments: dict[str, Any] | None = None
    ) -> AbstractContextManager[Any]:
        """Начинает запись обращения к инструменту."""
        ...

    def current_observation_id(self) -> str | None:
        """Возвращает идентификатор текущего этапа записи."""
        ...

    def trace_url(self) -> str | None:
        """Возвращает ссылку на запись хода анализа."""
        ...

    def flush(self) -> None:
        """Отправляет накопленные сведения о ходе анализа."""
        ...


class _NullSpan:
    """Заглушка записи этапа: ничего не отправляет и не сохраняет."""

    def update(self, **kwargs: Any) -> None:
        """Ничего не делает, потому что запись хода анализа выключена."""


class NullTracer:
    """Отключённая запись хода анализа: этапы выполняются без отправки сведений."""

    enabled = False
    trace_id: str | None = None

    def run(
        self, name: str, metadata: dict[str, Any] | None = None
    ) -> AbstractContextManager[Any]:
        """Не записывает запуск анализа."""
        return nullcontext(_NullSpan())

    def node(self, name: str, input: Any = None) -> AbstractContextManager[Any]:
        """Не записывает работу этапа анализа."""
        return nullcontext(_NullSpan())

    def tool(
        self, name: str, node: str, arguments: dict[str, Any] | None = None
    ) -> AbstractContextManager[Any]:
        """Не записывает обращение к инструменту."""
        return nullcontext(_NullSpan())

    def current_observation_id(self) -> str | None:
        """Возвращает пустое значение: текущий этап не записывается."""
        return None

    def trace_url(self) -> str | None:
        """Возвращает пустое значение: ссылки на запись нет."""
        return None

    def flush(self) -> None:
        """Ничего не отправляет."""


class LangfuseTracer:
    """Отправляет в сервис Langfuse сведения об этапах анализа и ответах модели."""

    enabled = True

    def __init__(self, client: Any) -> None:
        """Подготавливает отправку сведений о ходе анализа во внешний сервис наблюдения."""
        self._client = client
        self.trace_id: str | None = client.create_trace_id()

    @classmethod
    def create(cls, settings: Settings) -> "LangfuseTracer | NullTracer":
        """Включает запись хода анализа, если заданы нужные настройки."""
        if not settings.langfuse_enabled:
            return NullTracer()
        from langfuse import Langfuse

        client = Langfuse(
            public_key=settings.langfuse_public_key,
            secret_key=settings.langfuse_secret_key,
            host=settings.langfuse_host,
        )
        return cls(client)

    @contextmanager
    def run(self, name: str, metadata: dict[str, Any] | None = None) -> Iterator[Any]:
        """Начинает запись всего запуска анализа."""
        with self._client.start_as_current_observation(
            as_type="span",
            name=name,
            metadata=metadata,
            trace_context={"trace_id": self.trace_id},
        ) as span:
            yield span

    @contextmanager
    def node(self, name: str, input: Any = None) -> Iterator[Any]:
        """Записывает начало и результат одного этапа анализа."""
        with self._client.start_as_current_observation(
            as_type="span", name=name, input=input
        ) as span:
            yield span

    @contextmanager
    def tool(
        self, name: str, node: str, arguments: dict[str, Any] | None = None
    ) -> Iterator[Any]:
        """Записывает, какие данные запросил этап и что получил."""
        with self._client.start_as_current_observation(
            as_type="tool",
            name=f"tool:{name}",
            input=arguments or {},
            metadata={"node": node},
        ) as span:
            yield span

    def current_observation_id(self) -> str | None:
        """Возвращает идентификатор этапа, который выполняется сейчас."""
        return self._client.get_current_observation_id()

    def trace_url(self) -> str | None:
        """Возвращает ссылку на запись хода анализа для интерфейса.

        Langfuse запрашивает id проекта по сети: если сервис недоступен или ключи
        отклонены, прогон не должен падать — просто останется без ссылки на трейс.
        """
        try:
            return self._client.get_trace_url(trace_id=self.trace_id)
        except Exception as exc:  # noqa: BLE001
            log.warning(
                "Не удалось получить ссылку на трейс Langfuse: %s",
                str(exc)[:200],
                extra={"trace_id": self.trace_id},
            )
            return None

    def flush(self) -> None:
        """Отправляет накопленные сведения, прежде чем приложение завершится."""
        self._client.flush()


def create_tracer(settings: Settings | None = None) -> Tracer:
    """Включает запись хода анализа, если она настроена; иначе использует пустую заглушку."""
    return LangfuseTracer.create(settings or get_settings())
