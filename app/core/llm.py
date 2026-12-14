"""Подключает языковую модель и задаёт запасной ответ, если она недоступна."""

from typing import Any, Protocol

from app.core.config import Settings, get_settings
from app.core.tracing import NullTracer, Tracer, create_tracer


class LlmClient(Protocol):
    """Минимум, который нужен графу: один запрос — один текстовый ответ."""

    name: str

    def complete(
        self, system: str, user: str, *, node: str = "", prompt_name: str = ""
    ) -> str:
        """Отправляет запрос языковой модели и возвращает её ответ."""
        ...


class StubLlm:
    """Заглушка: отвечает пустым JSON, чтобы узел перешёл на детерминированное правило."""

    name = "stub"

    def complete(
        self, system: str, user: str, *, node: str = "", prompt_name: str = ""
    ) -> str:
        """Возвращает пустой ответ для режима без языковой модели."""
        return "{}"


def strip_json_fence(text: str) -> str:
    """Срезает ```json … ``` вокруг ответа: часть моделей оборачивает JSON в fence."""
    stripped = text.strip()
    if not stripped.startswith("```"):
        return stripped
    body = stripped.removeprefix("```")
    if body.lstrip().lower().startswith("json"):
        body = body.lstrip()[4:]
    return body.rsplit("```", 1)[0].strip()


class OpenAiLlm:
    """Отправляет запросы языковой модели, в том числе Yandex AI Studio."""

    name = "openai-compatible"

    def __init__(self, settings: Settings, tracer: Tracer | None = None) -> None:
        """Подготавливает соединение с языковой моделью."""
        import httpx

        self._tracer = tracer
        self._extra_body = dict(settings.llm_extra_body)
        self._model = settings.llm_model
        
        self.last_usage: dict[str, int] = {}
        self.model = settings.llm_model
        client_kwargs: dict[str, Any] = {
            "api_key": settings.llm_api_key,
            "base_url": settings.llm_base_url,
            "timeout": settings.llm_timeout_seconds,
        }
        if not settings.llm_verify_ssl or settings.llm_ca_bundle:
            client_kwargs["http_client"] = httpx.Client(
                verify=settings.llm_ca_bundle or False
            )
        
        if tracer is not None and tracer.enabled:
            from langfuse.openai import OpenAI
        else:
            from openai import OpenAI
        self._client = OpenAI(**client_kwargs)

    def complete(
        self, system: str, user: str, *, node: str = "", prompt_name: str = ""
    ) -> str:
        """Отправляет запрос модели и возвращает ответ."""
        kwargs: dict[str, Any] = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0,
            "stream": False,
        }
        if self._extra_body:
            kwargs["extra_body"] = self._extra_body
        if self._tracer is not None and self._tracer.enabled:
            kwargs["name"] = f"llm:{node or 'complete'}:{self._model}"
            kwargs["trace_id"] = self._tracer.trace_id
            kwargs["parent_observation_id"] = self._tracer.current_observation_id()
            kwargs["metadata"] = {
                "node": node,
                "prompt": prompt_name,
                "system_prompt": system[:1200],
                "user_payload_preview": user[:1200],
            }
        response = self._client.chat.completions.create(**kwargs)
        self.last_usage = _usage_of(response)
        return strip_json_fence(response.choices[0].message.content or "")


def _usage_of(response: Any) -> dict[str, int]:
    """Токены из ответа провайдера, если он их вернул. Нет `usage` — пустой словарь."""
    usage = getattr(response, "usage", None)
    if usage is None:
        return {}
    return {
        "prompt_tokens": int(getattr(usage, "prompt_tokens", 0) or 0),
        "completion_tokens": int(getattr(usage, "completion_tokens", 0) or 0),
    }


def get_llm(
    settings: Settings | None = None, tracer: Tracer | None = None
) -> LlmClient:
    """Выбирает клиента по наличию ключа. Импорт SDK ленивый — без ключа пакет не нужен."""
    settings = settings or get_settings()
    if not settings.llm_api_key:
        return StubLlm()
    return OpenAiLlm(settings, tracer or NullTracer())


def build_tracer(settings: Settings | None = None) -> Tracer:
    """Оставляет маршрут для графа: трейсер создаётся из тех же настроек."""
    return create_tracer(settings)
