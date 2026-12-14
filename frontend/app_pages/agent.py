"""Показывает результаты анализа, рекомендации и решения пользователя."""

import streamlit as st
from utils.api import ApiError, get_json, post_json

st.caption(
    "Запустите анализ цен, отзывов или полный обзор. Система сохранит новый результат и покажет "
    "гипотезы с источниками; последний запуск автоматически появится в «Сводном отчёте». "
    "Рекомендация — повод проверить идею, а не автоматическое решение за владельца магазина."
)

api = st.session_state.api_url

projects = get_json("/api/v1/projects", api)
if not projects:
    st.info("Сначала создайте проект и соберите данные (страницы «Каталог» и «Отзывы»).")
    st.stop()

names = {project["name"]: project["id"] for project in projects}
selected = st.selectbox("Проект", list(names))
project_id = names[selected]

NODE_LABELS = {
    "research_planner": "План: что анализировать",
    "data_quality_gate": "Проверка качества данных",
    "competitor_analyst": "Аналитик цен и ассортимента",
    "customer_analyst": "Аналитик отзывов",
    "market_opportunity_analyst": "Гипотезы и рекомендации",
    "opportunity_analyst": "Гипотезы и рекомендации",
    "critical_reviewer": "Проверка рекомендаций (Reviewer)",
    "report_generator": "Сборка отчёта",
}


def render_run_steps(run: dict) -> None:
    """Показывает ход прогона по узлам с длительностью и числом вызовов модели."""
    metrics = run.get("node_metrics") or []
    if not metrics:
        return
    st.subheader("Как шёл анализ")
    st.dataframe(
        [
            {
                "Шаг": NODE_LABELS.get(metric["name"], metric["name"]),
                "Длительность, мс": round(metric["duration_ms"]),
                "Вызовов модели": metric["llm_calls"],
                "Ошибка": metric.get("error") or "",
            }
            for metric in metrics
        ],
        hide_index=True,
    )
    usage = run.get("usage") or {}
    if usage:
        st.caption(
            f"Модель: {(run.get('model_settings') or {}).get('model', '—')} · "
            f"токенов: {usage.get('total_tokens', 0)} "
            f"(запрос {usage.get('prompt_tokens', 0)}, ответ {usage.get('completion_tokens', 0)})"
        )
    if run.get("prompt_versions"):
        st.caption(
            "Версии промптов: "
            + ", ".join(f"{name} v{version}" for name, version in run["prompt_versions"].items())
        )
    if not metrics or run.get("llm_calls", 0) == 0:
        st.caption(
            "Вызовов модели не было: до аналитиков прогон не дошёл, поэтому в трейсе Langfuse "
            "видны только шаги плана, проверки данных и отчёта."
        )


def launch_analysis(project_id: str, payload: dict) -> dict | None:
    """Запускает исследование и показывает понятный итог запроса."""
    with st.status(
        "Запрос отправлен. API анализирует данные и проверяет гипотезы…",
        expanded=True,
    ) as progress:
        try:
            run = post_json(
                f"/api/v1/projects/{project_id}/research/run",
                api,
                payload,
            )
        except ApiError as exc:
            progress.update(label="Анализ не завершён", state="error", expanded=True)
            st.error(f"Причина: {exc}")
            return None

        count = len(run.get("recommendations", []))
        
        
        if run.get("status") == "insufficient_data":
            progress.update(label="Данных для вывода не хватает", state="error", expanded=True)
            st.warning(
                "Анализ не дошёл до моделей: проверка качества данных не пройдена. "
                "Причины — ниже, в блоке «Что нужно исправить»."
            )
        elif run.get("errors"):
            progress.update(label="Анализ завершён с замечаниями", state="error", expanded=True)
            st.warning(
                f"Получен результат за {run.get('duration_ms', 0) / 1000:.1f} с, но были "
                f"сбои: рекомендаций — {count}, отклонено Reviewer-ом — "
                f"{len(run.get('rejected', []))}."
            )
        else:
            progress.update(label="Анализ завершён", state="complete", expanded=False)
            st.success(
                f"Получен результат за {run.get('duration_ms', 0) / 1000:.1f} с: "
                f"рекомендаций — {count}, отклонено Reviewer-ом — "
                f"{len(run.get('rejected', []))}, вызовов модели — {run.get('llm_calls', 0)}."
            )
        return run

with st.form("run"):
    question = st.text_input(
        "Что хотите выяснить?",
        value=st.query_params.get("q", "полный обзор категории"),
        help="Например: «почему наши цены выше конкурентов» или «на что жалуются покупатели».",
    )
    col1, col2, col3 = st.columns(3)
    prices = col1.checkbox("Цены", value=True)
    reviews = col2.checkbox("Отзывы", value=True)
    max_reviews = col3.number_input("Итераций доработки", min_value=0, max_value=5, value=2)
    submitted = st.form_submit_button("Запустить новый анализ", type="primary")

if submitted:
    st.session_state.agent_run = None
    st.session_state.agent_run_project_id = project_id
    st.session_state.agent_run = launch_analysis(
        project_id,
        {
            "question": question,
            "need_prices": prices,
            "need_reviews": reviews,
            "limits": {"max_iterations": int(max_reviews)},
        },
    )


if (
    st.query_params.get("auto") == "1"
    and st.session_state.get("agent_run_project_id") != project_id
):
    st.query_params.clear()
    st.session_state.agent_run_project_id = project_id
    st.session_state.agent_run = launch_analysis(
        project_id,
        {
            "question": question,
            "need_prices": prices,
            "need_reviews": reviews,
            "limits": {"max_iterations": int(max_reviews)},
        },
    )

st.subheader("Сравнение двух запусков")
st.caption(
    "Что изменилось между прогонами: число рекомендаций, отказы Reviewer-а и решения человека, "
    "а также какие выводы совпали по смыслу (область + заголовок), а какие появились только "
    "в одном прогоне."
)
runs = get_json(f"/api/v1/projects/{project_id}/research/runs", api, {"limit": 30})
if (
    runs
    and st.session_state.get("agent_run_project_id") != project_id
    and not submitted
):
    try:
        st.session_state.agent_run = get_json(
            f"/api/v1/projects/{project_id}/research-runs/{runs[0]['run_id']}",
            api,
        )
        st.session_state.agent_run_project_id = project_id
    except ApiError as exc:
        st.error(f"Не удалось восстановить последний результат: {exc}")

if len(runs) < 2:
    st.info("Для сравнения нужно хотя бы два прогона. Запустите исследование ещё раз.")
else:
    labels = {
        f"{item['created_at'][:16].replace('T', ' ')} · {item['question']} · "
        f"{item['recommendations']} рек.": item["run_id"]
        for item in runs
    }
    columns = st.columns(2)
    left_label = columns[0].selectbox("Первый прогон (было)", list(labels))
    right_label = columns[1].selectbox("Второй прогон (стало)", list(labels), index=1)
    if left_label == right_label:
        st.warning("Выбраны один и тот же прогон — разница будет нулевой.")
    try:
        comparison = get_json(
            f"/api/v1/projects/{project_id}/reports/compare",
            api,
            {"left": labels[left_label], "right": labels[right_label]},
        )
    except ApiError as exc:
        st.error(f"Сравнение недоступно: {exc}")
    else:
        left, right = comparison["left"], comparison["right"]
        
        
        def cell(value: object) -> str:
            return f"{value:+d}" if isinstance(value, int) and value != 0 else str(value)

        rows = [
            ("Вопрос", left["question"], right["question"], ""),
            (
                "Рекомендаций",
                left["recommendations"],
                right["recommendations"],
                right["recommendations"] - left["recommendations"],
            ),
            (
                "Отклонено Reviewer-ом",
                left["rejected_by_reviewer"],
                right["rejected_by_reviewer"],
                right["rejected_by_reviewer"] - left["rejected_by_reviewer"],
            ),
            (
                "Принято человеком",
                left["approved_by_human"],
                right["approved_by_human"],
                right["approved_by_human"] - left["approved_by_human"],
            ),
            (
                "Итераций доработки",
                left["iterations"],
                right["iterations"],
                right["iterations"] - left["iterations"],
            ),
            (
                "Вызовов модели",
                left["llm_calls"],
                right["llm_calls"],
                right["llm_calls"] - left["llm_calls"],
            ),
            (
                "Длительность, мс",
                left["duration_ms"],
                right["duration_ms"],
                right["duration_ms"] - left["duration_ms"],
            ),
        ]
        st.table(
            [
                {
                    "Показатель": name,
                    "Было": cell(before),
                    "Стало": cell(after),
                    "Δ": cell(delta),
                }
                for name, before, after, delta in rows
            ]
        )
        columns = st.columns(3)
        with columns[0]:
            st.markdown("**Совпали по смыслу**")
            st.write("\n".join(f"- {item}" for item in comparison["same_recommendations"]) or "—")
        with columns[1]:
            st.markdown("**Только в первом**")
            st.write("\n".join(f"- {item}" for item in comparison["only_left"]) or "—")
        with columns[2]:
            st.markdown("**Только во втором**")
            st.write("\n".join(f"- {item}" for item in comparison["only_right"]) or "—")

run = (
    st.session_state.get("agent_run")
    if st.session_state.get("agent_run_project_id") == project_id
    else None
)
if run is None:
    st.info("Для этого проекта пока нет сохранённого результата анализа.")
    st.stop()

quality = run.get("data_quality") or {}
if run["status"] == "insufficient_data":
    st.warning(
        "Запуск завершился, но рекомендации не сформированы: проверка качества данных "
        "не пройдена. Это не ошибка сервера."
    )
    missing = quality.get("missing") or ["данных для вывода не хватает"]
    st.markdown("**Что нужно исправить:**")
    for reason in missing:
        st.markdown(f"- {reason}")
    checks = quality.get("checks") or []
    if checks:
        st.table(
            [
                {
                    "Проверка": check["name"],
                    "Результат": "готово" if check["ok"] else "не пройдена",
                    "Что найдено": check["note"],
                }
                for check in checks
            ]
        )
    if any(
        not check["ok"] and check["name"] in {"compared_pairs", "coverage_rate", "freshness"}
        for check in checks
    ):
        st.caption(
            "Обновите сбор цен на странице «Сайты конкурентов», затем проверьте пары товаров "
            "на странице «Сравнение товаров» и запустите анализ ещё раз."
        )
        links = st.columns(2)
        links[0].page_link("app_pages/competitors.py", label="Обновить цены")
        links[1].page_link("app_pages/matching.py", label="Проверить пары товаров")
    if any(not check["ok"] and check["name"] == "reviews_total" for check in checks):
        st.page_link("app_pages/reviews.py", label="Собрать отзывы")
    if run.get("trace_url"):
        st.markdown(f"**Трейс прогона:** [открыть в Langfuse]({run['trace_url']})")
elif run["status"] == "completed":
    st.success(
        f"Анализ завершён: рекомендаций — {len(run['recommendations'])}, "
        f"отклонено Reviewer-ом — {len(run['rejected'])}."
    )

st.subheader("Что проверяли")
st.write(
    f"План: цены — {'да' if run['plan']['need_prices'] else 'нет'}, "
    f"отзывы — {'да' if run['plan']['need_reviews'] else 'нет'}. {run['plan']['rationale']}"
)
st.caption(
    f"Сопоставлено пар: {quality.get('compared', 0)} · "
    f"отзывов: {quality.get('reviews_total', 0)} · "
    f"итераций доработки: {run['iterations']} · вызовов модели: {run['llm_calls']} · "
    f"инструментов: {run['tool_calls']} · {run['duration_ms']} мс"
)


render_run_steps(run)

st.subheader("Рекомендации")
if not run["recommendations"]:
    st.info("Принятых рекомендаций нет — смотрите отклонённые ниже, там причина.")

for item in run["recommendations"]:
    with st.container(border=True):
        st.markdown(f"**{item['title']}**")
        st.write(item["hypothesis"])
        st.caption(
            f"Область: {item['business_area']} · уверенность: {item['confidence_level']} · "
            f"метрика: {item['expected_metric']} ({item['expected_direction']}) · "
            f"сформулировано: {item.get('generated_by', 'rule')}"
        )
        if item.get("why_now"):
            st.write(f"Почему сейчас: {item['why_now']}")
        st.info(f"Ограничения: {item['limitations']}")
        for evidence_id in item["evidence_ids"]:
            evidence = (run.get("evidence") or {}).get(evidence_id, {})
            if evidence:
                st.write(
                    f"- `{evidence_id[:8]}…` — {evidence.get('excerpt', '')} "
                    f"([источник]({evidence.get('source_url', '')}))"
                )
        col_ok, col_no = st.columns(2)
        if col_ok.button("Принять", key=f"ok-{item['recommendation_id']}"):
            post_json(
                f"/api/v1/projects/{project_id}/recommendations/{item['recommendation_id']}/decision",
                api,
                {"approved": True},
            )
            st.success("Рекомендация принята.")
        if col_no.button("Отклонить", key=f"no-{item['recommendation_id']}"):
            post_json(
                f"/api/v1/projects/{project_id}/recommendations/{item['recommendation_id']}/decision",
                api,
                {"approved": False},
            )
            st.warning("Рекомендация отклонена.")

if run["rejected"]:
    st.subheader("Отклонено Reviewer-ом")
    for item in run["rejected"]:
        with st.expander(item["title"]):
            st.write(item["hypothesis"])
            for reason in item.get("review_reasons") or []:
                st.write(f"- {reason}")

if run.get("trace_url"):
    st.markdown(f"**Трейс прогона:** [открыть в Langfuse]({run['trace_url']})")

for error in run.get("errors", []):
    st.warning(f"Граф: {error}")

st.subheader("История рекомендаций проекта")
status_map = {
    "draft": "черновик",
    "reviewed": "проверено",
    "approved": "принято",
    "rejected": "отклонено",
}
stored = get_json(f"/api/v1/projects/{project_id}/recommendations", api)
if stored["items"]:
    st.dataframe(
        [
            {
                "Заголовок": item["title"],
                "Область": item["business_area"],
                "Уверенность": item["confidence_level"],
                "Reviewer": "принято" if item["review_status"] == "approved" else "отклонено",
                "Статус": status_map.get(item["status"], item["status"]),
            }
            for item in stored["items"]
        ],
        hide_index=True,
    )
else:
    st.caption("Сохранённых рекомендаций пока нет.")
