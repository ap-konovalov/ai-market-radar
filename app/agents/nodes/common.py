"""Общие действия для этапов анализа: чтение инструкций, обращение к модели и получение времени."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from app.agents.schema import BudgetExceeded
from app.agents.state import AgentState
from app.core.llm import LlmClient
from app.core.prompts import PROMPT_DIR, version_of


def prompt(name: str) -> str:
    """Текст системного промпта узла: промпты лежат рядом с кодом, а не в строке."""
    return (PROMPT_DIR / f"{name}.md").read_text(encoding="utf-8")


def now_utc() -> datetime:
    return datetime.now(UTC)


def call_json(
    state: AgentState,
    node: str,
    prompt_name: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """Один вызов модели с учётом лимита. Любой сбой — исключение для вызывающего узла.

    Перед вызовом в `trace_meta` пишется версия промпта и отпечаток: даже при сбое видно,
    какие слова отправили.
    """
    llm: LlmClient | None = state.llm
    if llm is None:
        raise ValueError("клиент модели не передан")
    state.budget_or_default().next_llm()
    system = prompt(prompt_name)
    version = version_of(prompt_name, system).version
    state.trace_meta.append(
        {
            "node": node,
            "prompt": prompt_name,
            "prompt_version": version,
            "kind": "graph",
        }
    )
    state.budget_or_default().prompt_versions[prompt_name] = version
    text = llm.complete(
        system,
        json.dumps(payload, ensure_ascii=False, default=str),
        node=node,
        prompt_name=f"{prompt_name} v{version}",
    )
    usage = getattr(llm, "last_usage", None)
    if usage:
        state.budget_or_default().add_usage(
            int(usage.get("prompt_tokens", 0)), int(usage.get("completion_tokens", 0))
        )
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError(f"{node}: ответ модели не объект JSON")
    return data


def safe_llm(
    state: AgentState,
    node: str,
    prompt_name: str,
    payload: dict[str, Any],
    errors: list[str] | None = None,
) -> tuple[dict[str, Any] | None, str]:
    """Вызов модели без падения узла: возвращает (ответ, причина отказа).

    Лимит вызовов — такое же основание отказа, как ошибка провайдера: узел уходит на правило.
    В журнал ошибок BudgetExceeded пишется один раз, ошибка модели — с текстом.
    """
    try:
        return call_json(state, node, prompt_name, payload), ""
    except BudgetExceeded as exc:
        if errors is not None:
            errors.append(f"{node}: {exc}")
        return None, str(exc)
    except Exception as exc:  
        if errors is not None:
            errors.append(f"{node}: {str(exc)[:200]}")
        return None, f"{node}: {str(exc)[:200]}"


