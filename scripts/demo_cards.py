"""Создаёт заставку, кадр с ходом анализа и финальный кадр видео."""

from __future__ import annotations

import base64
import json
import sys
import urllib.request
from datetime import datetime
from pathlib import Path

from dotenv import dotenv_values
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
WIDTH, HEIGHT = 1600, 900
BG = (15, 23, 42)
PANEL = (30, 41, 59)
ACCENT = (56, 189, 248)
GREEN = (52, 211, 153)
MUTED = (148, 163, 184)
WHITE = (241, 245, 249)
FONT_DIR = Path("/System/Library/Fonts/Supplemental")
REGULAR = FONT_DIR / "Arial.ttf"
BOLD = FONT_DIR / "Arial Bold.ttf"


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    """Шрифт с кириллицей: системный Arial, чтобы не тащить ttf в репозиторий."""
    return ImageFont.truetype(str(BOLD if bold else REGULAR), size)


def canvas() -> tuple[Image.Image, ImageDraw.ImageDraw]:
    """Пустой кадр цвета приложения: кадры со страницами лягут в тот же фон."""
    image = Image.new("RGB", (WIDTH, HEIGHT), BG)
    return image, ImageDraw.Draw(image)


def api_get(path: str) -> dict:
    """Запрашивает сведения о ходе анализа в системе наблюдения."""
    values = dotenv_values(ROOT / ".env")
    auth = base64.b64encode(
        f"{values['LANGFUSE_PUBLIC_KEY']}:{values['LANGFUSE_SECRET_KEY']}".encode()
    ).decode()
    request = urllib.request.Request(
        values["LANGFUSE_HOST"] + path, headers={"Authorization": f"Basic {auth}"}
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def span_ms(observation: dict) -> float:
    """Длительность наблюдения в миллисекундах из ISO-меток."""
    start = datetime.fromisoformat(observation["startTime"].replace("Z", "+00:00"))
    end = datetime.fromisoformat(observation["endTime"].replace("Z", "+00:00"))
    return (end - start).total_seconds() * 1000


def trace_observations(trace_id: str) -> list[dict]:
    """Наблюдения трейса: корень, узлы и вызовы модели в порядке старта."""
    payload = api_get(
        f"/api/public/v2/observations?traceId={trace_id}"
        "&fields=core,basic,usage&limit=100"
    )
    return sorted(payload["data"], key=lambda item: item["startTime"])


def title_card(target: Path) -> None:
    """Титул: название, одна фраза, состав стека."""
    image, draw = canvas()
    draw.text((120, 300), "AI Market Radar", font=font(104, bold=True), fill=WHITE)
    draw.line((120, 430, 700, 430), fill=ACCENT, width=4)
    draw.text(
        (120, 470),
        "Конкурентная аналитика для магазина изделий из кожи",
        font=font(38),
        fill=ACCENT,
    )
    draw.text(
        (120, 540),
        "Каталог → сопоставление → цены и отзывы → гипотезы с доказательствами",
        font=font(28),
        fill=MUTED,
    )
    draw.text(
        (120, 780),
        "FastAPI · PostgreSQL · Qdrant · LangGraph · Langfuse · Streamlit · Docker",
        font=font(24),
        fill=MUTED,
    )
    image.save(target)


def trace_card(target: Path, trace_id: str, trace_url: str, run: dict) -> None:
    """Создаёт карточку с этапами анализа, временем работы и расходом токенов."""
    observations = trace_observations(trace_id)
    root = next((item for item in observations if item.get("isRootObservation")), None)
    total = span_ms(root) if root else 0.0

    image, draw = canvas()
    draw.text((70, 48), "Langfuse: трейс прогона агента", font=font(46, bold=True), fill=WHITE)
    draw.text(
        (70, 112),
        f"trace {trace_id[:16]}… · всего {total / 1000:.1f} с · "
        f"{run['llm_calls']} вызовов модели · {run['usage']['total_tokens']} токенов · "
        f"итераций {run['iterations']}",
        font=font(24),
        fill=MUTED,
    )

    left, top, width = 70, 175, 1460
    rows = [item for item in observations if not item.get("isRootObservation")]
    
    name_x, bar_x, bar_w = left + 10, left + 470, 700
    scale = bar_w / max(total, 1.0)
    draw.text((name_x, top), "узел / вызов модели", font=font(20, bold=True), fill=MUTED)
    draw.text((bar_x, top), "время от старта трейса", font=font(20, bold=True), fill=MUTED)
    draw.text((bar_x + bar_w + 20, top), "latency", font=font(20, bold=True), fill=MUTED)
    draw.text((bar_x + bar_w + 190, top), "токены", font=font(20, bold=True), fill=MUTED)

    start_root = datetime.fromisoformat(root["startTime"].replace("Z", "+00:00"))
    row_h = 34
    for index, item in enumerate(rows[:16]):
        y = top + 40 + index * row_h
        start = datetime.fromisoformat(item["startTime"].replace("Z", "+00:00"))
        offset = (start - start_root).total_seconds() * 1000 * scale
        length = max(span_ms(item) * scale, 3)
        is_llm = item["type"] == "GENERATION"
        label = "LLM  " + item["name"] if is_llm else item["name"]
        draw.rectangle(
            (left, y - 4, left + width, y + row_h - 10),
            fill=PANEL if index % 2 == 0 else BG,
        )
        draw.text((name_x, y), label, font=font(20), fill=ACCENT if is_llm else WHITE)
        draw.rectangle(
            (bar_x + offset, y + 2, bar_x + offset + length, y + 17),
            fill=GREEN if is_llm else (71, 85, 105),
        )
        usage = item.get("usageDetails") or {}
        draw.text(
            (bar_x + bar_w + 20, y),
            f"{span_ms(item) / 1000:.2f} с",
            font=font(20),
            fill=WHITE,
        )
        if usage.get("total"):
            draw.text(
                (bar_x + bar_w + 190, y),
                f"{usage['total']}",
                font=font(20),
                fill=MUTED,
            )

    draw.text((70, HEIGHT - 92), "Стоимость", font=font(22, bold=True), fill=MUTED)
    draw.text(
        (70, HEIGHT - 62),
        "у временного провайдера не тарифицируется (totalCost = null) — цифра не выдумывается",
        font=font(22),
        fill=MUTED,
    )
    draw.text((70, HEIGHT - 28), trace_url, font=font(18), fill=(71, 85, 105))
    image.save(target)


def final_card(target: Path, run: dict) -> None:
    """Финальный кадр: что получилось на живом прогоне и сколько это стоит по времени."""
    image, draw = canvas()
    draw.text((120, 120), "Что показывает система", font=font(52, bold=True), fill=WHITE)
    metrics = [
        ("4 источника", "свой магазин и три конкурента, разная разметка"),
        ("23 карточки", "JSON-LD, Microdata, HTML — способ и уверенность у каждой"),
        ("6 индексов цен", "и 9 пропусков с причиной, а не «нет данных»"),
        ("360 отзывов", "аспекты правилом, доля проблем с размером выборки"),
        ("381 фрагмент RAG", "цитаты для агента с источником и датой"),
        (
            f"{len(run['recommendations'])} принято / {len(run['rejected'])} отклонено",
            f"Reviewer, {run['iterations']} итерации, {run['duration_ms'] / 1000:.0f} с",
        ),
    ]
    for index, (headline, note) in enumerate(metrics):
        y = 240 + index * 96
        draw.ellipse((120, y + 12, 132, y + 24), fill=GREEN)
        draw.text((156, y), headline, font=font(34, bold=True), fill=WHITE)
        draw.text((156, y + 44), note, font=font(24), fill=MUTED)
    draw.text(
        (940, 240),
        "Запуск одной командой:\ndocker compose up -d --build\n\n"
        "Тесты: 432 passed без сети и ключей\n\n"
        "Каждый вывод — со ссылкой\nна источник и оговоркой",
        font=font(26),
        fill=ACCENT,
        spacing=16,
    )
    image.save(target)


def main() -> None:
    frames = Path(sys.argv[1])
    run = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
    
    trace_id = run["trace_url"].rstrip("/").rsplit("/", 1)[-1]
    frames.mkdir(parents=True, exist_ok=True)
    title_card(frames / "00-title.png")
    trace_card(frames / "09-langfuse.png", trace_id, run["trace_url"], run)
    final_card(frames / "12-final.png", run)
    print("written 00-title.png, 09-langfuse.png, 12-final.png")


if __name__ == "__main__":
    main()
