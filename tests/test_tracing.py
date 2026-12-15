"""Трейсинг: без ключей граф работает, с ключами — span-ы создаются."""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest

from app.agents.graph import run_research
from app.core.config import Settings
from app.core.llm import StubLlm, strip_json_fence
from app.core.tracing import LangfuseTracer, NullTracer, create_tracer


class FakeSpan:
    """Запоминает, что в него записали."""

    def __init__(self) -> None:
        self.updates: list[dict[str, Any]] = []

    def update(self, **kwargs: Any) -> None:
        """Складывает вывод узла в список."""
        self.updates.append(kwargs)


class FakeTracer(NullTracer):
    """Трейсер без сети: записывает открытые span-ы и их родителя."""

    def __init__(self) -> None:
        self.opened: list[tuple[str, dict[str, Any]]] = []
        self._stack: list[str] = []

    @contextmanager
    def _open(self, name: str, info: dict[str, Any]) -> Iterator[FakeSpan]:
        self.opened.append((name, info))
        self._stack.append(name)
        try:
            yield FakeSpan()
        finally:
            self._stack.pop()

    def run(self, name: str, metadata: dict[str, Any] | None = None) -> Any:
        """Открывает корневой span прогона."""
        return self._open(name, {"metadata": metadata})

    def node(self, name: str, input: Any = None) -> Any:
        """Открывает span узла внутри прогона."""
        parent = self._stack[-1] if self._stack else None
        return self._open(name, {"input": input, "parent": parent})


def test_without_keys_tracer_is_disabled() -> None:
    """Нет пары ключей — трейсер выключен, приложение работает."""
    tracer = create_tracer(Settings(_env_file=None))

    assert isinstance(tracer, NullTracer)
    assert tracer.enabled is False
    assert tracer.trace_url() is None


def test_partial_keys_do_not_enable_tracing() -> None:
    """Один ключ без второго — всё ещё выключено: пара нужна целиком."""
    settings = Settings(_env_file=None, langfuse_public_key="pk-lf-x")

    assert create_tracer(settings).enabled is False


def test_null_tracer_contexts_are_silent() -> None:
    """Заглушка принимает те же вызовы, что и настоящий трейсер."""
    tracer = NullTracer()
    with tracer.run("run", {"a": 1}) as run_span:
        with tracer.node("node", input={"b": 2}) as node_span:
            node_span.update(output={"ok": True})
        run_span.update(output={"ok": True})

    assert tracer.current_observation_id() is None


def test_graph_opens_one_run_and_one_span_per_node(db_session) -> None:
    """Иерархия: прогон открывается первым, узлы — внутри него, по одному на узел."""
    from tests.test_agents_graph import _priced_project

    tracer = FakeTracer()
    project = _priced_project(db_session)

    run_research(
        db_session,
        project.id,
        need_reviews=False,
        tracer=tracer,
        llm=StubLlm(),
    )

    names = [name for name, _ in tracer.opened]
    assert names[0] == "research-run"
    for expected in (
        "research_planner",
        "data_quality_gate",
        "competitor_analyst",
        "opportunity_analyst",
        "critical_reviewer",
        "report_generator",
    ):
        assert expected in names
    assert all(info["parent"] == "research-run" for _, info in tracer.opened[1:])


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ('{"a": 1}', '{"a": 1}'),
        ('```json\n{"a": 1}\n```', '{"a": 1}'),
        ('```\n{"a": 1}\n```', '{"a": 1}'),
        ('  ```JSON {"a": 1} ```  ', '{"a": 1}'),
    ],
)
def test_json_fence_is_stripped(raw: str, expected: str) -> None:
    """Модель может обернуть JSON в fence: разбор должен это пережить."""
    assert strip_json_fence(raw) == expected


def test_inner_backticks_are_preserved() -> None:
    """Режем по последнему fence: тройные бэктики внутри строки не должны обрезать JSON."""
    raw = '```json\n{"a": "x```y"}\n```'

    assert strip_json_fence(raw) == '{"a": "x```y"}'


class _FailingLangfuseClient:
    """Клиент Langfuse, который не может получить ссылку на трейс."""

    def create_trace_id(self) -> str:
        """Возвращает id трейса, как настоящий клиент."""
        return "trace-1"

    def get_trace_url(self, trace_id: str) -> str:
        """Имитирует отказ сервиса Langfuse."""
        raise RuntimeError("403 Forbidden")


def test_trace_url_failure_does_not_break_run() -> None:
    """Недоступный Langfuse не роняет прогон: ссылки на трейс просто нет."""
    tracer = LangfuseTracer(_FailingLangfuseClient())

    assert tracer.trace_url() is None
