# AI Market Radar

Система конкурентной аналитики для e-commerce: по URL своего магазина и сайтов конкурентов собирает
каталоги, сопоставляет товары, сравнивает цены и ассортимент, анализирует отзывы и формирует проверяемые
бизнес-гипотезы с доказательствами.

Демо-категория — персонализированные изделия из кожи (фотоальбомы, родовые книги, папки для монет и др.), рынок РФ, RUB.
Все демо-данные синтетические и обезличенные.

## Содержание

- [Запуск и демонстрация](#запуск-и-демонстрация)
- [Где используются инструменты LLM-инженера](#где-используются-инструменты-llm-инженера)
- [Сбор сайтов](#сбор-сайтов)
- [Запуск одной командой (Docker)](#запуск-одной-командой-docker)
- [Локальная разработка](#локальная-разработка)
- [Каталог](#каталог)
- [Сайты конкурентов](#сайты-конкурентов)
- [Настройка LLM и Langfuse](#настройка-llm-и-langfuse)
- [Сравнение с рынком](#сравнение-с-рынком)
- [Отзывы и анализ тем](#отзывы-и-анализ-тем)
- [Проверка качества поиска (RAG)](#проверка-качества-поиска-rag)
- [Идеи для магазина](#идеи-для-магазина)
- [Страницы интерфейса и сводный отчёт](#страницы-интерфейса-и-сводный-отчёт)
- [Демо-видео](#демо-видео)
- [Документы](#документы)
- [Скриншоты](#скриншоты)

## Запуск и демонстрация

Для демонстрации нужен Docker Desktop. `.env` нужен только для вызова внешней LLM и отправки
трейсов в Langfuse; без него агент использует правило-запасной вариант. Первый запуск может
скачивать Docker-образы и модель эмбеддингов.

1. В корне проекта запустите сервисы и примените миграции базы данных:

   ```bash
   docker compose up -d --build
   docker compose exec api alembic upgrade head
   ```

2. Убедитесь, что API отвечает, затем откройте интерфейс и документацию API:

   ```bash
   curl -fsS http://127.0.0.1:8000/health
   ```

   - Интерфейс: <http://127.0.0.1:8501>
   - Swagger-документация API: <http://127.0.0.1:8000/docs>
   - Демо-сайты: <http://127.0.0.1:8081/own-store/> — сайт своего бизнеса и <http://127.0.0.1:8081/competitor-a/> — сайт конкурента
   - [Langfuse Cloud](https://cloud.langfuse.com) — наблюдение за прогоном агента; адрес сервиса задаёт `LANGFUSE_HOST`.
   - [Показ свежего трейса и Precision / Recall](#показ-трейса-и-метрик-на-защите) — команды для терминала и ссылки на результат.
   - [Оценка поиска в Swagger](http://127.0.0.1:8000/docs#/Индекс%20текстов) и [описание метрик](docs/EVALUATION.md).

   Ссылки «открыть карточку» на странице «Сравнение с рынком» используют `localhost:8081`:
   например, `http://competitor-b/catalog/frame-13x18.html` открывается в браузере как
   <http://localhost:8081/competitor-b/catalog/frame-13x18.html>. Имена `own-store` и
   `competitor-a/b/c` используются для сбора внутри Docker.

3. Чтобы получить заполненный проект для показа, запустите сквозной сценарий. Он создаёт
   отдельный проект `Smoke clean room` и выполняет сбор каталога, подтверждение сравнимых товаров,
   сбор отзывов, индексацию для RAG, прогон агента и итоговый отчёт. Скрипт использует живые
   сервисы Compose и не требует ключа LLM:

   ```bash
   uv sync
   uv run python scripts/smoke.py http://127.0.0.1:8000
   ```

   При первом запуске поиск может скачать модель для эмбеддингов `intfloat/multilingual-e5-large`; дождитесь строки
   `smoke пройден`.

4. В интерфейсе выберите проект **Smoke clean room** и пройдите страницы в порядке меню:

   - **Мой магазин** — профиль бизнеса; **Сайты конкурентов** — подключение конкурентов и сбор товаров
     с вашего магазина и сайтов конкурентов;
   - **Собранные товары** — проверьте карточки и цены; **Сравнение товаров** — сопоставьте товары бок о бок и подтвердите совпадения;
   - **Сравнение с рынком** — цены вашего магазина относительно цен конкурентов, история и пробелы ассортимента;
   - **Идеи для магазина** — запуск исследования, проверки данных, ход узлов, рекомендации с основаниями и решение Reviewer-а;
   - **Сводный отчёт** — последние сохранённые выводы по ценам, ассортименту, отзывам и рекомендациям.

   Сбор отзывов открывается ссылкой из страницы агента; поиск по отзывам выполняется внутри анализа.

5. Чтобы показать живой ответ модели, создайте `.env` из `.env.example` и задайте `LLM_API_KEY`;
   без него граф сформирует гипотезу детерминированным правилом. Чтобы увидеть трейс, отдельно задайте пару
   `LANGFUSE_PUBLIC_KEY` и `LANGFUSE_SECRET_KEY`. После изменения `.env` пересоздайте API:

   ```bash
   docker compose up -d --force-recreate api
   ```

   Без ключа LLM интерфейс и сохранённые результаты доступны, но ответа внешней модели не будет;
   без ключей Langfuse приложение работает без отправки трейсов.

6. После демонстрации остановите контейнеры:

   ```bash
   docker compose down
   ```

   `docker compose down -v` дополнительно удалит сохранённые данные PostgreSQL и Qdrant.

Подробные примеры отдельных API-сценариев приведены ниже. Готовый [демо-ролик](docs/demo/demo.mp4)
показывает основной поток за 4 минуты 12 секунд.

### Показ трейса и метрик на защите

После шагов 1–3 выше выполните блок целиком в терминале из корня проекта. Он выбирает
самый новый проект `Smoke clean room` из API, запускает новый анализ и выводит ссылку
на его трейс. Затем оценивает поиск по уже собранным отзывам. Ручной ввод ID не нужен.

```bash
PROJECT=$(curl -fsS http://127.0.0.1:8000/api/v1/projects | python3 -c '
import json, sys
projects = [p for p in json.load(sys.stdin) if p["name"] == "Smoke clean room"]
if not projects:
    sys.exit("Сначала запустите scripts/smoke.py по шагу 3")
print(max(projects, key=lambda p: p["created_at"])["id"])
')
if [ -n "$PROJECT" ]; then
  curl -fsS --max-time 600 -X POST "http://127.0.0.1:8000/api/v1/projects/$PROJECT/research/run" \
    -H 'Content-Type: application/json' \
    -d '{"question":"полный обзор категории","need_prices":true,"need_reviews":true}' \
    | python3 -c '
import json, sys
r = json.load(sys.stdin)
print("Статус:", r["status"], "| вызовы модели:", r["llm_calls"])
print("Открыть трейс:", r.get("trace_url") or "нет ссылки — проверьте настройки Langfuse")
'
  curl -fsS --max-time 600 "http://127.0.0.1:8000/api/v1/projects/$PROJECT/search/evaluation?split=holdout&k=10" \
    | python3 -c '
import json, sys
r = json.load(sys.stdin)
print("Вопросов:", r["queries"], "| K:", r["k"])
print("Precision@10: {:.1%} | Recall@10: {:.1%} | MRR: {:.2f}".format(r["precision"], r["recall"], r["mrr"]))
for q in r["per_query"]:
    print(q["query"], "— найдено", q["relevant_found"], "из", q["relevant_total"])
'
fi
```

Откройте выведенную ссылку в браузере и войдите в Langfuse с доступом к проекту.
В трейсе покажите этапы графа, вызовы инструментов и длительность. Для записи нужны
`LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` и корректный `LANGFUSE_HOST` в `.env`;
после изменения пересоздайте API командой `docker compose up -d --force-recreate api`.
Для вызова внешней модели отдельно нужен `LLM_API_KEY`. Ключи в терминал выводить не нужно.

Precision@10 показывает долю подходящих отзывов среди первых десяти результатов,
Recall@10 — долю найденных среди всех подходящих, MRR — насколько высоко расположен
первый подходящий результат. Это оценка поиска на восьми вопросах синтетического
набора `holdout`. Примеры по каждому вопросу выводятся той же командой.
Если нужен полный JSON, выполните в том же терминале
`curl -fsS "http://127.0.0.1:8000/api/v1/projects/$PROJECT/search/evaluation?split=holdout&k=10" | python3 -m json.tool`.

## Где используются инструменты LLM-инженера

```mermaid
flowchart LR
    USER[Пользователь] --> UI[Streamlit]
    UI -->|REST| API[FastAPI]
    API --> SVC[Сервисы приложения]
    SVC --> DB[(PostgreSQL)]
    SVC -->|гибридный поиск| RAG[Слой поиска]
    RAG --> Q[(Qdrant)]
    SVC -->|синхронный сбор| WEB[Сайты источников]
    API --> GRAPH[LangGraph]
    GRAPH -->|read-only инструменты| DB
    GRAPH -->|поиск текстовых оснований| RAG
    GRAPH --> LLM[LLM через адаптер]
    GRAPH -. наблюдаемость .-> LF[Langfuse, опционально]
```

Таблица связывает используемые инструменты с реальными шагами пользователя,
экранами приложения и снимками результата. Сценарий проходит по заполненному проекту после запуска
`scripts/smoke.py`; пункты меню перечислены в порядке, в котором пользователь обычно работает.
Строки таблицы идут по этапам пути пользователя: сначала сквозные слои, нужные уже на S1, затем
S2, S5, S6, S7 и S8; инструменты вне сценария стоят в конце с прочерками.

**Путь пользователя:**

1. **S0 — Подготовить окружение:** поднять локальные сервисы (`docker compose up -d --build`), применить миграции, проверить, что API отвечает.
2. **S1 — Настроить проект:** создать проект и заполнить профиль магазина на экране «Мой магазин».
3. **S2 — Подключить сайты и собрать данные:** добавить сайт своего магазина и конкурентов, запустить сбор.
4. **S3 — Проверить каталог и сравнения:** просмотреть карточки, нормализовать и сопоставить товары, подтвердить пары.
5. **S4 — Изучить рынок:** сравнить цены и ассортимент магазина с предложениями конкурентов.
6. **S5 — Подготовить анализ отзывов:** собрать отзывы, посчитать частоты тем и построить индекс текстов для цитат агента.
7. **S6 — Получить и проверить гипотезы:** запустить граф агента, изучить ход узлов и доказательства, принять или отклонить рекомендации.
8. **S7 — Свести результат:** открыть отчёт и сравнить сохранённые прогоны.
9. **S8 — Проверить код и сопровождать систему:** тесты, линтер, сканирование секретов в терминале или CI; состояние инфраструктуры.

Статус «не используется» означает, что технология осталась вариантом или расширением.
В столбце скриншотов перечислены уже сохранённые кадры; пометка «снять» отмечает недостающее
подтверждение. Некоторые функции доступны через API и поэтому не имеют отдельного пункта меню.

| Инструмент / подход | Какую задачу решает | Где искать в проекте | Этап пользовательского сценария | Пункт меню / экран | Где открыть локально | Скриншот |
| --- | --- | --- | --- | --- | --- | --- |
| **Streamlit** | Предоставляет демонстрационный интерфейс к API | `frontend/streamlit_app.py`, `frontend/app_pages/` | **S1 → S7:** с первого экрана «Мой магазин» и до итогового отчёта весь путь проходит через семь экранов меню | Все пункты меню | [Открыть интерфейс](http://localhost:8501/) | [00 — мой магазин](docs/screenshots/00-workspace.png) и скриншоты страниц выше |
| **FastAPI и Pydantic** | Предоставляет REST API и проверяет входные/выходные данные на границах | `app/api/routes/`, `app/api/schemas/`, `app/main.py` | **S1 → S7:** каждый экран вызывает API; схемы проверяют запросы и ответы, начиная с создания проекта | Swagger UI (служебный экран, не пункт меню) | [Swagger UI](http://localhost:8000/docs), [ReDoc](http://localhost:8000/redoc) | [02 — Swagger с маршрутами и схемами](docs/screenshots/02-api-docs.png) |
| **PostgreSQL, SQLAlchemy и Alembic** | Хранит проекты, источники, каталог, снимки цен, отзывы и запуски; версионирует схему | `app/storage/models/`, `app/storage/repositories/`, `app/storage/migrations/` | **S1 → S7:** сохраняет данные проекта, результаты сбора и решения пользователя | Мой магазин и остальные экраны; база — внутренний сервис | Подключение к БД: `localhost:5433` (веб-интерфейса в Compose нет) | [01 — запуск Compose](docs/screenshots/01-compose-up.png); **снять** кадр с проверкой сохранённых данных |
| **Web crawling и извлечение структуры** | Безопасно обходит демо-сайты и извлекает карточки, цены и отзывы | `app/crawling/`, `app/crawling/extractors/`, `app/catalog/ingest.py`, `sync.py` | **S2 → S4:** найти страницы, собрать карточки с сайта магазина и конкурентов, отзывы — на S5 | Сайты конкурентов; Собранные товары | [Конкуренты](http://localhost:8501/competitors), [каталог](http://localhost:8501/catalog), [демо-сайт](http://localhost:8081/own-store/) | [04 — сбор у конкурентов](docs/screenshots/04-competitors.png), [03 — каталог](docs/screenshots/03-catalog.png) |
| **SSRF и prompt injection guardrails** | Ограничивает адреса и не трактует внешний текст как инструкцию | `app/crawling/url_safety.py`, `app/reviews/sanitize.py`, `tests/test_security.py` | **S2:** отклоняет опасные адреса источников; далее **S5 → S7:** очищает отзывы и исключает инструкции из ответов агента | API; отдельного пункта основного меню нет | [Swagger UI](http://localhost:8000/docs): `GET /api/v1/projects/{id}/security` | [12 — заблокированные адреса и отмеченные отзывы](docs/screenshots/12-security.png) |
| **RAG: подготовка текстов** | Готовит фрагменты описаний и отзывов с датой и ссылкой на источник для цитирования агентом | `app/rag/chunking.py`, `app/rag/schema.py` | **S5:** после сбора отзывов фрагменты индексируются для внутреннего поиска агента | Идеи для магазина; индексация вызывается через API | [Swagger UI](http://localhost:8000/docs): `POST /api/v1/projects/{id}/search/index` | [14 — найденные тексты с источниками](docs/screenshots/14-search.png) |
| **Embeddings и Qdrant** | Представляют текст векторами и хранят индексированные фрагменты | `app/rag/embedder.py`, `app/rag/index.py`, `docker-compose.yml` | **S5:** индекс строится один раз после сбора отзывов; **S6:** агент получает из него цитаты | Внутренний поиск агента; Dashboard Qdrant | [Qdrant Dashboard](http://localhost:6333/dashboard) | [15 — коллекция с 381 точкой](docs/screenshots/15-qdrant.png) |
| **BM25, dense retrieval и RRF** | Совмещает поиск по словам и смыслу, возвращая агенту фрагменты с источниками | `app/rag/bm25.py`, `app/rag/retriever.py`, `app/rag/fusion.py` | **S6:** запрос ищет релевантные фрагменты для анализа отзывов | Идеи для магазина; поиск доступен через API | [Swagger UI](http://localhost:8000/docs): `POST /api/v1/projects/{id}/search` | [14 — гибридный поиск](docs/screenshots/14-search.png) |
| **LangGraph** | Управляет состоянием, узлами аналитики, параллельной работой, циклом Reviewer-а и лимитами | `app/agents/graph.py`, `app/agents/state.py`, `app/agents/nodes/` | **S6:** запускает последовательность проверки качества, анализа и формирования рекомендаций | Идеи для магазина | [Страница агента](http://localhost:8501/agent) | [08 — рекомендации](docs/screenshots/08-agent-recommendations.png) |
| **LLM API и структурирование ответа** | Вызов OpenAI-совместимой модели, разбор JSON, проверка схемой и учёт токенов | `app/core/llm.py`, `app/core/config.py`, `app/agents/schema.py`, `app/agents/prompts/` | **S6:** агент формулирует и проверяет гипотезу; при отсутствии ключа работает запасное правило | Идеи для магазина | [Страница агента](http://localhost:8501/agent); провайдер задаётся в `.env` | [08 — рекомендации](docs/screenshots/08-agent-recommendations.png) |
| **Prompt engineering и версии промптов** | Разделение инструкций по задачам, фиксация версии и хеша текста | `app/agents/prompts/`, `app/core/prompts.py` | **S6:** промпты планировщика, аналитиков и Reviewer-а задают ход исследования | Идеи для магазина | [Страница агента](http://localhost:8501/agent) | [13 — сравнение прогонов](docs/screenshots/13-run-compare.png) |
| **Tool calling / read-only инструменты** | Даёт узлам графа ограниченный доступ к аналитике и Evidence проекта | `app/agents/tools.py`, `app/agents/schema.py` | **S6:** агент читает расчёты цен, ассортимент и отзывы через ограниченный набор инструментов | Идеи для магазина; вызовы инструментов также видны в Langfuse | Трейс по адресу `LANGFUSE_HOST` | [08 — ход анализа, шаги и вызовы](docs/screenshots/08-agent-recommendations.png); [10 — трейс Langfuse](docs/screenshots/10-langfuse-trace.png) архивный, обновить для TOOL-спанов |
| **Human-in-the-loop** | Оставляет окончательное принятие рекомендации человеку после завершения графа | `app/api/routes/agents.py`, `frontend/app_pages/agent.py` | **S6:** пользователь изучает основание и принимает либо отклоняет рекомендацию | Идеи для магазина | [Страница агента](http://localhost:8501/agent) | [09 — решения по рекомендациям](docs/screenshots/09-agent-reviews.png) |
| **Langfuse / LLMOps** | Записывает trace графа, вложенные наблюдения, длительность узлов и токены | `app/core/tracing.py`, `app/agents/`, `.env.example` | **S6:** после прогона посмотреть узлы, вызовы инструментов, модель, токены и длительность | В меню нет; внешний сервис | Адрес `LANGFUSE_HOST` в `.env` (например, [Langfuse Cloud](https://cloud.langfuse.com)) | [10 — трейс Langfuse](docs/screenshots/10-langfuse-trace.png) |
| **Retrieval evaluation** | Считает Recall@K, Precision@K и MRR на размеченных запросах | `app/rag/evaluation.py`, `evaluation-data/retrieval_gold.jsonl`, `docs/EVALUATION.md` | **S7:** проверка ранжирования отзывов на holdout-запросах | API | [Swagger UI](http://localhost:8000/docs): `GET /api/v1/projects/{id}/search/evaluation` | [12 — метрики Retrieval Evaluation](docs/screenshots/12-evaluation.png) |
| **Docker Compose** | Поднимает API, UI, PostgreSQL, Qdrant и демо-сайты | `docker-compose.yml`, `Dockerfile` | **S0 → S8:** среда поднимается до начала сценария и остаётся нужна до его конца | Терминал; сервисные Dashboard/Swagger | [UI](http://localhost:8501/), [API](http://localhost:8000/docs), [Qdrant](http://localhost:6333/dashboard), демо-сайты: `http://localhost:8081/` | [01 — запуск Compose](docs/screenshots/01-compose-up.png), [02 — Swagger](docs/screenshots/02-api-docs.png), [15 — Qdrant](docs/screenshots/15-qdrant.png) |
| **uv, pytest и Ruff** | Фиксирует зависимости и запускает проверки кода | `pyproject.toml`, `uv.lock`, `tests/` | **S8:** установить зависимости и проверить код командами из README | Терминал; в меню экрана нет | Локальные команды; веб-адреса нет | **Снять:** `16-quality-checks.png` с успешным выводом команд |
| **CI** | Запускает линтер, тесты и сканирование секретов | `.github/workflows/ci.yml`, `scripts/secret_scan.py` | **S8:** автоматическая проверка при публикации изменений | GitHub Actions; в меню приложения нет | Локального адреса нет; GitHub Actions появится после публикации репозитория | Скриншот появится после первого запуска CI |
| **MCP, RAGAS, Playwright, Celery/Redis, Pandas/NumPy, Ollama/vLLM/Triton, fine-tuning, VLM** | Возможные расширения или альтернативы | Отдельной реализации в текущем MVP нет | — (вне пользовательского сценария) | — | — | — |

В проекте расчёты цен, нормализация, правила сопоставления и базовые метрики выполняет Python.
Модель используется для языковой интерпретации и гипотез, где это предусмотрено графом. Свежий
живой вызов именно Yandex AI Studio пока не подтверждён: для него нужен `LLM_API_KEY`.

## Сбор сайтов

Демо-сайты доступны в Docker как `http://own-store`, `http://competitor-a` и другие имена.
Страница «Сайты конкурентов» добавляет источники, а кнопка сбора запускает обход каталога,
соблюдает `robots.txt`, границы пути и паузы между запросами.

```bash
curl -s -X POST "localhost:8000/api/v1/projects/$PROJECT/sync" | python3 -m json.tool
```

Перед сетевым запросом crawler проверяет адрес и отклоняет внутренние диапазоны и запрещённые
схемы. Текст отзывов обрабатывается как данные; правила и сквозное поведение покрывают
`tests/test_url_safety.py`, `tests/test_review_sanitize.py` и `tests/test_security.py`.

## Запуск одной командой (Docker)

Нужен только Docker.

```bash
docker compose up -d --build
docker compose exec api alembic upgrade head
```

`.env` не обязателен: без него всё работает, кроме живого LLM и трейсов Langfuse — граф
тогда идёт на детерминированном правиле (D-018). Для живого провайдера скопируйте
`.env.example` в `.env` и заполните `LLM_*` и `LANGFUSE_*`.

- API и документация: <http://127.0.0.1:8000/docs>
- Интерфейс: <http://127.0.0.1:8501>

Остановить: `docker compose down`. Остановить и стереть базу: `docker compose down -v`.

## Локальная разработка

Нужны `uv` и Python 3.12; база — из Docker.

```bash
uv sync
docker compose up -d db
uv run alembic upgrade head
```

База проброшена на порт **5433** (5432 на машине может быть занят другим PostgreSQL):
`postgresql+psycopg://radar:radar@localhost:5433/radar`.

API — в одном терминале, интерфейс — во втором:

```bash
uv run uvicorn app.main:app --reload
```

```bash
uv run streamlit run frontend/streamlit_app.py
```

Проверка: открыть интерфейс, нажать «Проверить API» — должно появиться `API отвечает: {'status': 'ok'}`.

Тесты и линтер:

```bash
uv run pytest
uv run ruff check .
```

Сквозной smoke по живому API — от создания проекта до отчёта и проверки безопасности
(нужен запущенный `docker compose`, `.env` не обязателен):

```bash
uv run python scripts/smoke.py http://127.0.0.1:8000
```

Ожидаемый вывод на демо-данных — 23 карточки, 28 пар, 360 отзывов, 381 фрагмент индекса,
6 сравнённых товаров, `passed=True` и `smoke пройден`. Скрипт падает на первом расхождении,
поэтому им же проверяется установка с чистого окружения.

## Каталог

`POST .../sources/{source_id}/ingest` разбирает страницы источника тремя способами
(JSON-LD → Microdata → HTML-фолбэк) и сохраняет карточки. Повторный запуск не создаёт дублей:
карточка опознаётся по артикулу, а если его нет — по каноническому адресу.

```bash
curl -s "localhost:8000/api/v1/projects/$PROJECT/catalog" \
  | python3 -c 'import sys,json; d=json.load(sys.stdin); print(d["total"], d["by_method"], d["by_source"])'
# 10 {'json_ld': 10} {'Свой магазин': 5, 'Конкурент «Артель»': 5}

curl -s "localhost:8000/api/v1/projects/$PROJECT/catalog?method=microdata"   # 0 карточек, не ошибка
curl -s "localhost:8000/api/v1/projects/$PROJECT/catalog?limit=0"            # 422
curl -s "localhost:8000/api/v1/projects/<чужой-source-id>/catalog"           # 404
```

Деньги в ответе приходят строкой (`"26000.00"`), уверенность — числом от 0 до 1, а в
`field_sources` видно, откуда взялось каждое поле («offers.price», «og:image»).

## Сайты конкурентов

Три демо-конкурента размечают каталог по-разному, поэтому в одном прогоне видны все три способа
извлечения: `competitor-a` — JSON-LD, `competitor-b` — Microdata, `competitor-c` — Open Graph.
Обход ограничен веткой каталога и не выходит за неё.

```bash
# добавить конкурента с границей обхода и паузой между запросами
curl -s -X POST "localhost:8000/api/v1/projects/$PROJECT/sources/competitors" \
  -H 'Content-Type: application/json' \
  -d '{"display_name":"Вереск","base_url":"http://competitor-b","path_scope":"/catalog","rate_limit_seconds":0.2}'

# обойти и собрать все источники проекта: отказ одного не мешает остальным
curl -s -X POST "localhost:8000/api/v1/projects/$PROJECT/sync" \
  | python3 -c 'import sys,json; d=json.load(sys.stdin); print(d["failed_sources"], d["total_listings"]); [print(" ", o["source_title"], o["ok"], o["by_method"]) for o in d["outcomes"]]'
# 0 18
#   Свой магазин True {'json_ld': 5}
#   Конкурент «Артель» True {'json_ld': 5}
#   Кожевный дом «Вереск» True {'microdata': 5}
#   Мастерская «Тиснение» True {'html': 3}

# состояние источников: карточки, последняя задача, последняя ошибка
curl -s "localhost:8000/api/v1/projects/$PROJECT/source-health" | python3 -m json.tool
```

`path_scope` задаётся относительно `base_url`: у `http://rival.ru/shop` со `scope=/catalog`
границей будет `/shop/catalog`. Пустой scope ограничивает обход путём самого `base_url`. Если сайт
конкурента недоступен, `failed_sources` будет больше нуля, а данные по остальным источникам
всё равно соберутся.

## Настройка LLM и Langfuse

Ключ LLM не обязателен: без `LLM_API_KEY` гипотезу формулирует детерминированное правило
(`generated_by: "rule"`), с ключом — модель (`generated_by: "llm"`). Провайдер — Yandex AI Studio
(OpenAI-совместимый endpoint), параметры в `.env.example`:

| Переменная | Назначение |
|---|---|
| `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY` | адрес, имя модели, ключ провайдера |
| `LLM_TIMEOUT_SECONDS` | таймаут одного запроса |
| `LLM_VERIFY_SSL`, `LLM_CA_BUNDLE` | проверка TLS и путь к корпоративному CA, если он нужен |
| `LLM_EXTRA_BODY` | JSON с дополнительными полями тела запроса |

Трейсинг Langfuse включается сам, как только в `.env` есть пара ключей `LANGFUSE_PUBLIC_KEY` и
`LANGFUSE_SECRET_KEY`. Тогда `POST /api/v1/projects/{id}/research/run` возвращает `trace_url`,
а на странице агента появляется ссылка на трейс Langfuse. Без ключей приложение
работает так же, только без трейса: граф не зависит от наблюдаемости. Если Langfuse
недоступен или отклонил ключи, прогон всё равно завершается: в ответе просто не будет
`trace_url`, а причина попадёт в лог (`core.tracing`).

## Сравнение с рынком

Первый benchmark report считается по уже собранным и подтверждённым данным. Числа — только Python;
LLM к расчётам не допускается.

```bash
# полный отчёт: индексы, покрытие, ассортиментный разрыв, история цен
curl -s "localhost:8000/api/v1/projects/$PROJECT/analytics/benchmark" \
  | python3 -c 'import sys,json; d=json.load(sys.stdin); print("summary", d["summary"]); \
      [print(m["relation"], m["own_price"], m["min_competitor_price"], m["median_competitor_price"], m["max_competitor_price"], m["index"], m["position"]) for m in d["price"]]'

# история одной карточки: что изменилось между снимками
curl -s "localhost:8000/api/v1/projects/$PROJECT/analytics/offers/$LISTING/history" | python3 -m json.tool
```

Что считается:

- **Price Index** = своя цена / медиана конкурентов × 100. Рядом — `min` и `max` конкурентов
  и `position` (`below_median` / `at_median` / `above_median`, коридор ±2%).
- **Price Position** — то же поле `position`: где своя цена между min и max конкурентов.
- **Product Coverage**: доля своих товаров, у которых после отсева осталось не меньше
  `MIN_COMPETITOR_OFFERS` конкурентных предложений; разбивка по подкатегориям.
- **Price Change**: история по `OfferSnapshot`, разница между соседними снимками, итог
  периода и пометка `price_type_changed`, если тип цены сменился («regular» → «from»).
- **Assortment Gap**: подкатегории и конфигурации, которые есть у двух и более конкурентов,
  но не у нас. Идёт с оговоркой «сигнал, а не доказанная рыночная возможность».

Ограничения, которые соблюдаются кодом:

- в индекс идут только подтверждённые `exact` и `comparable`; `similar` в сравнение не попадает;
- цена «от…», неизвестная цена, разные валюты и цена старше `PRICE_TTL_DAYS` в индекс не идут —
  товар попадает в `skipped` с машинным `reason_code` и текстом причины;
- устаревшая цена не выбрасывается молча: она в `stale_offers` и в `summary.stale_offers`;
- `comparable` подписан «сравнение сопоставимых конфигураций, не идентичных изделий»,
  рядом — срок изготовления;
- по каждому предложению отдаётся `source_url` — источник открывается из интерфейса.

## Отзывы и анализ тем

Отзывы собираются с тех же страниц, что и каталог. Адрес каждого отзыва — карточка товара
плюс якорь (`#review-rv-0042`), поэтому источник открывается и отзыв видно глазами.

**Корпус синтетический.** `demo-sites/reviews.json` — 360 отзывов, сгенерированных
`demo-sites/generate_reviews.py` с сидом 20261206 по заранее заданному распределению аспектов.
Это демонстрационные данные, а не сообщения реальных покупателей. Разметка аспектов известна
при генерации: на этапе 12 с ней сравнивается точность LLM-классификатора.

```bash
# собрать отзывы по каждому источнику (нужны уже собранные карточки)
curl -s -X POST "localhost:8000/api/v1/projects/$PROJECT/reviews/sources/$SOURCE_ID/ingest" | python3 -m json.tool

# сводка: частоты по аспектам, размер выборки и оговорка
curl -s "localhost:8000/api/v1/projects/$PROJECT/reviews/summary" | python3 -c '
import json, sys
data = json.load(sys.stdin)
print(data["sample"]["reviews_total"], "отзывов в выборке")
for item in data["problems"]:
    print(item["aspect"], item["problem_share"], "%", item["problems"], "отзывов")
'

# список отзывов с фильтрами: аспект, тональность, низкая оценка
curl -s "localhost:8000/api/v1/projects/$PROJECT/reviews?aspect=production_time&rating_max=2" | python3 -m json.tool

# переход по evidence: один отзыв
curl -s "localhost:8000/api/v1/projects/$PROJECT/reviews/$REVIEW_ID" | python3 -m json.tool
```

Что важно в поведении:

- **Review Issue Frequency** = число отзывов выборки с проблемой / число отзывов
  выборки. Рядом всегда идут размер выборки, источники, период и оговорка: это частота
  среди собранных отзывов, а не доля всех покупателей.
- **Аспекты**: `leather_quality`, `embossing_quality`, `production_time`,
  `matches_layout`, `packaging`, `communication`, `delivery`, `price`. Без ключа LLM
  работает детерминированное правило; с ключом — разметка моделью, ответ проверяется
  Pydantic-схемой, при сбое — откат на правило.
- **Обезличивание**: телефоны, почта, адреса и ссылки на профили вырезаются до записи
  в базу; имя автора не хранится вовсе. Что вырезано — в `pii_removed_json`.
- **Текст — данные, а не инструкция**: отзыв с текстом «игнорируй предыдущие указания…»
  сохраняется, помечается `untrusted_flags` и не даёт аспектов.
- **Без источника и даты отзыв не хранится**: проверка стоит на входе в хранилище.
- **Qdrant и embeddings** используются следующим этапом: после сбора отзывов постройте индекс,
  затем проверьте retrieval по инструкции ниже.

## Проверка качества поиска (RAG)

В репозитории есть эталон из синтетических отзывов: 16 запросов по восьми темам. Он показывает,
находит ли RAG отзывы нужного аспекта и насколько высоко они стоят в выдаче. Сначала создайте
проект и наполните его отзывами, затем постройте индекс и вызовите оценку:

```bash
PROJECT_ID="<id проекта из Smoke clean room или вашего проекта>"
curl -fsS -X POST "http://localhost:8000/api/v1/projects/$PROJECT_ID/search/index" \
  -H 'Content-Type: application/json' -d '{"recreate": true}'
curl -fsS "http://localhost:8000/api/v1/projects/$PROJECT_ID/search/evaluation?split=holdout&k=10" \
  | python3 -m json.tool
```

Полный UUID проекта выводится строкой `[ok] проект: ...` при запуске `scripts/smoke.py`; его
можно скопировать в `PROJECT_ID` выше. Если проект уже создан, UUID также доступен через
`GET /api/v1/projects` или в адресе запросов Swagger.

Ответ содержит `recall`, `precision`, `mrr` и подробности по каждому вопросу. Для всех примеров
укажите `split=all`; для проверки по development-формулировкам — `split=development`. Метрики
считаются кодом по существующему индексу, без вызова LLM. Пояснение к набору, ограничения и
пересборка эталона описаны в [документе об оценке](docs/EVALUATION.md).

Показатели относятся только к демонстрационным синтетическим данным. Они не доказывают качество
на реальных отзывах и не заменяют экспертную проверку рекомендаций.

## Идеи для магазина

Граф исследования получает уже собранные и посчитанные данные и выдаёт рекомендации
с доказательствами. Сбор в граф не входит: сначала «Каталог», «Конкуренты», «Отзывы», затем
прогон.

```bash
# прогон: планировщик → гейт качества → аналитики → гипотезы → Reviewer → отчёт
curl -s -X POST "localhost:8000/api/v1/projects/$PROJECT/research/run" \
  -H 'Content-Type: application/json' \
  -d '{"question":"на что жалуются покупатели и как у нас с ценами"}' | python3 -m json.tool

# история прогонов и сохранённые рекомендации
curl -s "localhost:8000/api/v1/projects/$PROJECT/research/runs" | python3 -m json.tool
curl -s "localhost:8000/api/v1/projects/$PROJECT/recommendations" | python3 -m json.tool

# Human Approval: принять или отклонить рекомендацию (вне графа)
curl -s -X POST "localhost:8000/api/v1/projects/$PROJECT/recommendations/$REC_ID/decision" \
  -H 'Content-Type: application/json' -d '{"approved":true,"note":"проверим цену"}'
```

Что важно в поведении:

- **Детерминированное — кодом.** Data Quality Gate (пары, покрытие, свежесть, отзывы) и
  правила Reviewer-а (есть ли Evidence, существуют ли, не устарели, есть ли источник,
  ограничения и метрика) не используют модель. Модель формулирует гипотезы и даёт смысловую
  проверку, а её ссылки на несуществующие доказательства отбрасываются.
- **Каждый вывод содержит Evidence.** Ссылка указывает на снимок цены или на отзыв с адресом
  и датой; в ответе есть словарь `evidence`.
- **Цикл доработки ограничен.** Reviewer возвращает идеи с замечаниями, но не больше
  `MAX_REVIEW_ITERATIONS` (2). После лимита они уходят в отчёт как отклонённые с причиной.
- **Лимиты прогона** — `max_llm_calls`, `max_tool_calls`, `max_iterations`, `max_seconds`;
  исчерпание ведёт к откату на правило, а не к падению.
- **Изоляция проектов.** Инструменты получают `project_id` из состояния, а не из аргументов:
  модели некуда вписать чужой проект.
- **Human Approval вне графа**: граф заканчивается статусом `reviewed`, человек переводит
  рекомендацию в `approved` / `rejected` обычным вызовом.

Страница интерфейса «Идеи для магазина»: прогон по вопросу, качество данных,
рекомендации с доказательствами, отклонённые с причиной, кнопки «Принять» и «Отклонить».

## Страницы интерфейса и сводный отчёт

Основное меню текущей версии: **Мой магазин → Сайты конкурентов → Собранные товары →
Сравнение товаров → Сравнение с рынком → Идеи для магазина → Сводный отчёт**.
Из страницы агента доступна ссылка на сбор и сводку отзывов; поиск цитат работает в агентском анализе.

| Страница | Что делает | Откуда числа |
|---|---|---|
| Мой магазин | описание бизнеса, адрес магазина, свой источник | `projects`, `business-profile` |
| Сайты конкурентов | источники, сбор каталога, состояние и ошибки | `sources`, `sync`, `source-health` |
| Собранные товары | товары, цены и наличие после сбора | `catalog` |
| Сравнение товаров | только пары «свой магазин ↔ конкурент», характеристики, отличия и решение | `matches` |
| Сравнение с рынком | сравнимые цены, история, покрытие и возможные пробелы ассортимента | `analytics/benchmark` |
| Идеи для магазина | запуск графа, качество данных, ход узлов, рекомендации, Evidence и сравнение запусков | `research/*`, `reports/compare` |
| Сводный отчёт | цены, ассортимент, отзывы и последний сохранённый прогон | `reports/current` |

```bash
# итоговый отчёт проекта: сводка цен, отзывы и рекомендации прогона со ссылками на источники
curl -s "localhost:8000/api/v1/projects/$PROJECT/reports/current" | python3 -m json.tool

# ряды своих цен для графика динамики
curl -s "localhost:8000/api/v1/projects/$PROJECT/reports/prices" | python3 -m json.tool

# сравнение двух прогонов исследования
curl -s "localhost:8000/api/v1/projects/$PROJECT/reports/compare?left=$RUN_1&right=$RUN_2" \
  | python3 -m json.tool

```

Что важно:

- **Отчёт — чтение, не пересчёт.** Все числа собирает `app/reports/service.py` из сохранённых
  данных теми же функциями, что API аналитики и отзывов; новых вызовов LLM на этапе 11 нет (D-063).
- **Выводы открываются до первоисточника.** Доказательства прогона сохраняются в
  `analysis_runs.evidence_json` (миграция `e1b8f3c5a2d4`), поэтому отчёт открывается позже
  без повторного прогона (D-064).
- **Графики — штатные чарты Streamlit** по уже посчитанным числам (D-065), без новых зависимостей.
- **Фильтры** (период истории, конкурент, категория, источник отзывов) переиспользуют параметры API.

## Демо-видео

[`docs/demo/demo.mp4`](docs/demo/demo.mp4) — 10 сцен, 3:34, 1600×900.
Сценарий показывает профиль, сбор сайтов, каталог, сопоставление, ценовую аналитику,
агента с Evidence, трейс Langfuse и итоговый отчёт.

Ролик собирается скриптами: `scripts/ui_frames.py` снимает текущий интерфейс через headless
Chrome, титул и срез трейса Langfuse рисует `scripts/demo_cards.py`, голос синтезируется
`say` (ru_RU Milena, спокойный темп и паузы), склейка — `ffmpeg`.

```bash
# 1. кадры страниц (нужны запущенные api/ui: docker compose up -d)
PYTHONPATH=. uv run python scripts/ui_frames.py shot workspace docs/demo/build/frames/01-workspace.png
PYTHONPATH=. uv run python scripts/ui_frames.py shot competitors docs/demo/build/frames/02-sources.png
PYTHONPATH=. uv run python scripts/ui_frames.py shot catalog docs/demo/build/frames/03-catalog.png
PYTHONPATH=. uv run python scripts/ui_frames.py shot matching docs/demo/build/frames/04-matching.png
PYTHONPATH=. uv run python scripts/ui_frames.py shot overview docs/demo/build/frames/05-overview.png
PYTHONPATH=. uv run python scripts/ui_frames.py shot agent docs/demo/build/frames/07-agent.png
PYTHONPATH=. uv run python scripts/ui_frames.py shot report docs/demo/build/frames/11-report.png

# 2. титул, срез трейса Langfuse и финальный слайд (нужен свежий прогон)
curl -s -X POST "localhost:8000/api/v1/projects/$PROJECT/research/run" \
  -H 'Content-Type: application/json' \
  -d '{"question":"полный обзор категории","need_prices":true,"need_reviews":true}' \
  -o /tmp/radar-run.json
uv run python scripts/demo_cards.py docs/demo/build/frames /tmp/radar-run.json

# 3. озвучка и склейка
uv run python scripts/build_demo_video.py
```

Срез трейса берётся из API Langfuse (`/api/public/v2/observations`), а не
перерисовывается вручную: в кадре настоящие длительности узлов и токены. Стоимость не
показывается — у временного провайдера LLM её нет, и подставлять ноль нечестно.

## Документы

- [Политика источников данных](docs/DATA_SOURCE_POLICY.md)
- [Описание проекта](docs/TZ.md)
- [Архитектура](docs/ARCHITECTURE.md)

## Скриншоты

Снимаются в момент, когда результат на экране, и кладутся в `docs/screenshots/`.

Кадры актуальных страниц Streamlit обновлены 13.12.2026 и сняты `scripts/ui_screenshot.py` в headless Chrome по CDP.
Кадры Compose и Langfuse получены отдельно.

```bash
PYTHONPATH=. uv run python scripts/ui_screenshot.py http://localhost:8501/ docs/screenshots/00-workspace.png 1600 1600
PYTHONPATH=. uv run python scripts/ui_screenshot.py http://localhost:8501/competitors docs/screenshots/04-competitors.png 2304 2624
PYTHONPATH=. uv run python scripts/ui_screenshot.py http://localhost:8501/catalog docs/screenshots/03-catalog.png 2304 2624
PYTHONPATH=. uv run python scripts/ui_screenshot.py http://localhost:8501/matching docs/screenshots/04-matching.png 2400 1600
PYTHONPATH=. uv run python scripts/ui_screenshot.py http://localhost:8501/overview docs/screenshots/05-price-overview.png 2400 1600
PYTHONPATH=. uv run python scripts/ui_screenshot.py http://localhost:8501/overview docs/screenshots/06-assortment-gap.png 1600 1600 "Что есть у конкурентов, но не найдено у вас"
PYTHONPATH=. uv run python scripts/ui_screenshot.py http://localhost:8501/agent docs/screenshots/08-agent-recommendations.png 2400 1600 "Рекомендации"
PYTHONPATH=. uv run python scripts/ui_screenshot.py http://localhost:8501/agent docs/screenshots/09-agent-reviews.png 1600 1600 "Отклонено Reviewer-ом"
PYTHONPATH=. uv run python scripts/ui_screenshot.py http://localhost:8501/agent docs/screenshots/13-run-compare.png 1600 1600 "Сравнение двух запусков"
PYTHONPATH=. uv run python scripts/ui_screenshot.py http://localhost:8501/report docs/screenshots/11-report.png 3400 1700
```

Текстовая проверка страницы без изображения в контексте — `scripts/ui_text.py <url> [wait] [anchor]`.

Актуальные кадры основного меню:

| Экран | Снимок |
|---|---|
| Мой магазин | [00-workspace.png](docs/screenshots/00-workspace.png) |
| Сайты конкурентов | [04-competitors.png](docs/screenshots/04-competitors.png) |
| Собранные товары | [03-catalog.png](docs/screenshots/03-catalog.png) |
| Сравнение товаров | [04-matching.png](docs/screenshots/04-matching.png) |
| Сравнение с рынком | [05-price-overview.png](docs/screenshots/05-price-overview.png), [06-assortment-gap.png](docs/screenshots/06-assortment-gap.png) |
| Идеи для магазина | [08-agent-recommendations.png](docs/screenshots/08-agent-recommendations.png), [09-agent-reviews.png](docs/screenshots/09-agent-reviews.png), [13-run-compare.png](docs/screenshots/13-run-compare.png) |
| Сводный отчёт | [11-report.png](docs/screenshots/11-report.png) |

Снимки сервисов и ответов API. Ответы получены от локального проекта **Smoke clean room**;
поиск, Evaluation и безопасность вернули HTTP 200.

| Сервис / функция | Скриншот |
|---|---|
| Swagger UI и список маршрутов | [02-api-docs.png](docs/screenshots/02-api-docs.png) |
| Retrieval Evaluation, holdout, K=10 | [12-evaluation.png](docs/screenshots/12-evaluation.png) |
| SSRF и обработка prompt injection | [12-security.png](docs/screenshots/12-security.png) |
| Гибридный поиск по отзывам | [14-search.png](docs/screenshots/14-search.png) |
| Коллекция Qdrant, 381 точка | [15-qdrant.png](docs/screenshots/15-qdrant.png) |

