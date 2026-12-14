"""Собирает демонстрационное видео из снимков страниц и звука."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "docs" / "demo" / "build"
FRAMES = BUILD / "frames"
OUTPUT = ROOT / "docs" / "demo" / "demo.mp4"
VOICE = "Milena"
RATE = 145
PAUSE_SECONDS = 1.9
WIDTH, HEIGHT = 1600, 900
FPS = 25
MIN_DURATION, MAX_DURATION = 180.0, 300.0



SCENES: list[tuple[str, str]] = [
    (
        "00-title",
        "AI Market Radar — система конкурентной аналитики для небольшого магазина. "
        "Она собирает каталоги своего сайта и конкурентов, сопоставляет товары, "
        "считает цены и разбирает отзывы, а затем предлагает бизнес-гипотезы "
        "со ссылками на источник и оговорками.",
    ),
    (
        "01-workspace",
        "Проблема знакомая: цены и ассортимент конкурентов разбирают вручную, "
        "в таблицах, и к следующей неделе данные устаревают. "
        "Работа начинается с профиля бизнеса: название, адрес магазина, валюта, "
        "цели и целевая аудитория. Этот профиль объясняет отчёту, с чем именно мы сравниваем.",
    ),
    (
        "02-sources",
        "Дальше подключаются источники: свой магазин и три конкурента. "
        "У каждого — граница обхода и пауза между запросами, чтобы не создавать нагрузку. "
        "Сбор идёт одной командой, а страница показывает состояние каждого источника "
        "и причины пропусков, а не молчаливое «нет данных».",
    ),
    (
        "03-catalog",
        "Каталог извлекается тремя способами: разметка JSON-LD, Microdata и разбор обычного HTML. "
        "Для каждой карточки видно, каким способом добыто поле и с какой уверенностью. "
        "Это важно для проверки на практике: видно, что цифра не придумана, "
        "а взята с конкретного адреса.",
    ),
    (
        "04-matching",
        "Одинаковые товары у разных магазинов сопоставляются каскадом: сначала по штрихкоду, "
        "затем по артикулу и бренду, затем по модели и эталонной конфигурации. "
        "Спорные пары не угадываются — они уходят в очередь на подтверждение человеком. "
        "Подтверждение пары открывает расчёт ценового индекса для товара.",
    ),
    (
        "05-overview",
        "На выходе аналитика: индекс цены по каждому товару, "
        "минимум, медиана и максимум конкурентов, "
        "история изменения цен по дням и ассортиментный разрыв по подкатегориям. "
        "Товары, которые не участвовали в сравнении, перечислены отдельно — "
        "с причиной, а не просто выпадают из отчёта.",
    ),
    (
        "07-agent",
        "Главная часть — исследование агентом. LangGraph запускает планировщик и проверку качества "
        "данных, затем два аналитика работают параллельно: цены и отзывы. "
        "Дальше гипотезы проходят Critical Reviewer с циклом доработки, "
        "и у каждой остаётся Evidence со ссылкой, ожидаемая метрика и ограничения.",
    ),
    (
        "09-langfuse",
        "Все прогоны видны в Langfuse. На кадре — настоящий трейс: корневой прогон, "
        "узлы графа и вызовы модели с длительностью и токенами. "
        "Видно, что дольше всего работает Reviewer и сколько токенов ушло. "
        "Стоимость не показана специально: у временного провайдера её нет, "
        "и подставлять ноль нельзя.",
    ),
    (
        "11-report",
        "Итоговый отчёт собирается без вызова модели: цены, покрытие, потребности покупателей "
        "и принятые рекомендации с доказательствами. Все числа — из базы, "
        "все выводы — со ссылкой на источник. Это и есть ответ на исходную задачу, "
        "ради которого всё строилось.",
    ),
    (
        "12-final",
        "Запуск одной командой через Docker Compose, зависимости зафиксированы, "
        "тесты проходят без сети и ключей. README проведён по реальному запуску, "
        "метрики не выдуманы, у каждой цифры есть проверка. Спасибо за внимание.",
    ),
]


def run(cmd: list[str]) -> str:
    """Выполняет команду и возвращает stdout; ненулевой код — ошибка сборки."""
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise SystemExit(f"{cmd[0]}: {result.stderr.strip()[:400]}")
    return result.stdout


def narration(text: str, target: Path) -> float:
    """Синтез фразы и её длительность в секундах."""
    run(["say", "-v", VOICE, "-r", str(RATE), "-o", str(target), text])
    return float(run([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "csv=p=0", str(target),
    ]).strip())


def frame_filter(index: int, duration: float) -> str:
    """Кадр целиком, по центру тёмной подложки: страница остаётся читаемой.

    У сцены два входа: картинка (`2 * index`) и голос (`2 * index + 1`).
    """
    return (
        f"[{2 * index}:v]scale={WIDTH - 20}:{HEIGHT}:force_original_aspect_ratio=decrease,"
        f"pad={WIDTH}:{HEIGHT}:(ow-iw)/2:(oh-ih)/2:color=0x0F172A,setsar=1,"
        f"trim=duration={duration:.2f},setpts=PTS-STARTPTS[v{index}]"
    )


def audio_filter(index: int, duration: float) -> str:
    """Голос с паузой в начале, добитый тишиной до конца кадра."""
    return (
        f"[{2 * index + 1}:a]adelay=800|800,apad,atrim=duration={duration:.2f},"
        f"asetpts=PTS-STARTPTS[a{index}]"
    )


def main() -> None:
    if not FRAMES.exists():
        raise SystemExit(f"нет кадров: {FRAMES}")

    missing = [slug for slug, _ in SCENES if not (FRAMES / f"{slug}.png").exists()]
    if missing:
        raise SystemExit("нет кадров: " + ", ".join(missing))

    inputs: list[str] = []
    filters: list[str] = []
    concat: list[str] = []
    timeline: list[dict[str, object]] = []
    cursor = 0.0
    for index, (slug, text) in enumerate(SCENES):
        audio = BUILD / f"{slug}.aiff"
        speech = narration(text, audio)
        duration = round(speech + PAUSE_SECONDS, 2)
        inputs += ["-loop", "1", "-framerate", str(FPS),
                   "-i", str(FRAMES / f"{slug}.png"), "-i", str(audio)]
        filters.append(frame_filter(index, duration))
        filters.append(audio_filter(index, duration))
        concat.append(f"[v{index}][a{index}]")
        timeline.append({
            "scene": slug, "text": text, "start": round(cursor, 2),
            "duration": duration, "speech": round(speech, 2),
        })
        cursor += duration

    filter_complex = ";".join(filters) + ";" + "".join(concat) + \
        f"concat=n={len(SCENES)}:v=1:a=1[vout][aout]"
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    run([
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *inputs,
        "-filter_complex", filter_complex,
        "-map", "[vout]", "-map", "[aout]",
        "-c:v", "libx264", "-preset", "medium", "-crf", "20",
        "-pix_fmt", "yuv420p", "-r", str(FPS),
        "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart",
        str(OUTPUT),
    ])
    (BUILD / "timeline.json").write_text(
        json.dumps(timeline, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    actual = float(run([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "csv=p=0", str(OUTPUT),
    ]).strip())
    print(f"written {OUTPUT.relative_to(ROOT)} — {actual:.1f} с, {len(SCENES)} сцен")
    if not MIN_DURATION <= actual <= MAX_DURATION:
        print(
            f"длительность вне {MIN_DURATION:.0f}–{MAX_DURATION:.0f} с: "
            "правь текст сцен или RATE",
            file=sys.stderr,
        )
        sys.exit(2)


if __name__ == "__main__":
    main()
