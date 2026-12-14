"""Проверяет, что ключи и пароли не попали в файлы проекта."""

from __future__ import annotations

import re
import sys
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRS = {
    ".git", ".venv", "private-data", "__pycache__", ".pytest_cache", ".ruff_cache",
    ".idea", "build", "node_modules", ".mypy_cache",
}
SKIP_NAMES = {".env", ".DS_Store"}
SECRET_KEYS = re.compile(r"(KEY|SECRET|TOKEN|PASSWORD)", re.IGNORECASE)
TEXT_SUFFIXES = {
    ".py", ".md", ".json", ".jsonl", ".yml", ".yaml", ".toml", ".txt", ".sh",
    ".example", ".conf", ".html", ".cfg", ".ini", ".env",
}
MIN_SECRET_LEN = 8
PATTERNS = {
    "похоже на ключ провайдера": re.compile(r"\b(sk|pk-lf|sk-lf)-[A-Za-z0-9]{8,}"),
    "приватный ключ": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
}


def secret_values() -> list[tuple[str, str]]:
    """Пары «имя переменной — значение» для всего, что лежит в `.env` с секретным именем."""
    env_file = ROOT / ".env"
    if not env_file.exists():
        return []
    return [
        (name, value.strip())
        for name, value in dotenv_values(env_file).items()
        if value and SECRET_KEYS.search(name) and len(value.strip()) >= MIN_SECRET_LEN
    ]


def iter_files() -> list[Path]:
    """Файлы, которые попадут в репозиторий: без служебных папок и самого `.env`."""
    result = []
    for path in ROOT.rglob("*"):
        if not path.is_file() or path.name in SKIP_NAMES:
            continue
        if any(part in SKIP_DIRS for part in path.relative_to(ROOT).parts):
            continue
        if path.suffix.lower() in TEXT_SUFFIXES or path.name == ".env.example":
            result.append(path)
    return result


def main() -> int:
    problems: list[str] = []
    secrets = secret_values()
    for path in iter_files():
        try:
            text = path.read_text(errors="ignore")
        except OSError:
            continue
        relative = path.relative_to(ROOT)
        for name, value in secrets:
            if value in text:
                problems.append(f"{relative}: значение {name} из .env")
        for label, pattern in PATTERNS.items():
            for match in pattern.finditer(text):
                problems.append(f"{relative}: {label} — {match.group(0)[:12]}…")

    if problems:
        print(f"НАЙДЕНО {len(problems)} совпадений:")
        for line in problems:
            print(" -", line)
        return 1
    print(
        f"Чисто: {len(secrets)} секретных значений из .env, "
        f"проверено файлов — {len(iter_files())}."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
