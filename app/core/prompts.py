"""Хранит версии инструкций, которые приложение отправляет языковой модели."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

PROMPT_DIR = Path(__file__).resolve().parents[1] / "agents" / "prompts"


PROMPT_VERSIONS: dict[str, str] = {
    "planner": "1.0.0",
    "competitor_analyst": "1.0.0",
    "customer_analyst": "1.0.0",
    "opportunity": "1.0.0",
    "reviewer": "1.0.0",
}


@dataclass(frozen=True)
class PromptVersion:
    """Версия промпта для журнала прогона: имя, версия и отпечаток содержимого."""

    name: str
    version: str
    sha256: str

    def as_dict(self) -> dict[str, str]:
        """Возвращает сведения о версии инструкции в виде словаря."""
        return {"name": self.name, "version": self.version, "sha256": self.sha256}


def _read(name: str) -> str:
    return (PROMPT_DIR / f"{name}.md").read_text(encoding="utf-8")


def version_of(name: str, text: str | None = None) -> PromptVersion:
    """Версия и отпечаток промпта. `text` позволяет посчитать отпечаток для подмены."""
    body = text if text is not None else _read(name)
    digest = hashlib.sha256(body.encode("utf-8")).hexdigest()[:16]
    return PromptVersion(name=name, version=PROMPT_VERSIONS.get(name, "0.0.0"), sha256=digest)


def all_versions() -> dict[str, dict[str, str]]:
    """Все известные версии: для отчёта и для проверки, что файлы на месте."""
    return {name: version_of(name).as_dict() for name in PROMPT_VERSIONS}
