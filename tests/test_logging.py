"""Тесты structured logging и устойчивости загрузчика."""

import json
import logging
from collections.abc import Iterator

import pytest

from app.core.logging import JsonFormatter, configure_logging, get_logger


@pytest.fixture
def captured_logs() -> Iterator[list[str]]:
    """Перехватывает то, что уходит в stdout, через подменённый обработчик."""
    lines: list[str] = []

    class _Collector(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            lines.append(self.format(record))

    root = logging.getLogger()
    handler = _Collector()
    handler.setFormatter(JsonFormatter())
    root.addHandler(handler)
    root.setLevel("INFO")
    try:
        yield lines
    finally:
        root.removeHandler(handler)


def test_event_is_one_json_line_with_fields(captured_logs: list[str]) -> None:
    log = get_logger("test.module")
    log.info("sync started", extra={"project_id": "p-1", "sources": 4})

    assert len(captured_logs) == 1
    payload = json.loads(captured_logs[0])
    assert payload["msg"] == "sync started"
    assert payload["logger"] == "test.module"
    assert payload["level"] == "INFO"
    assert payload["project_id"] == "p-1"
    assert payload["sources"] == 4
    assert "ts" in payload


def test_exception_is_a_string_not_a_traceback_field(captured_logs: list[str]) -> None:
    log = get_logger("test.errors")
    try:
        raise ValueError("bad input")
    except ValueError:
        log.exception("fetch failed", extra={"url": "http://own-store/p/1"})

    payload = json.loads(captured_logs[0])
    assert payload["url"] == "http://own-store/p/1"
    assert "ValueError: bad input" in payload["exc"]


def test_configure_logging_is_idempotent() -> None:
    configure_logging("INFO")
    configure_logging("INFO")
    # Повторная настройка не должна копить обработчики: иначе каждая строка печатается дважды.
    assert len(logging.getLogger().handlers) == 1
