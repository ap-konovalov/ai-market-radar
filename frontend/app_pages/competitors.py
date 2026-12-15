"""Позволяет подключить сайты конкурентов и собрать их товары."""

import streamlit as st
from utils.api import ApiError, get_json, post_json

DEMO = [
    ("Конкурент «Артель»", "http://competitor-a"),
    ("Кожевный дом «Вереск»", "http://competitor-b"),
    ("Мастерская «Тиснение»", "http://competitor-c"),
]

COUNTRY_NAMES = {
    "AM": "Армения",
    "BY": "Беларусь",
    "KZ": "Казахстан",
    "KG": "Кыргызстан",
    "RU": "Россия",
}

api = st.session_state.api_url

try:
    projects = get_json("/api/v1/projects", api)
except ApiError as exc:
    st.error(f"Не удалось загрузить список магазинов: {exc}")
    st.stop()

if not projects:
    st.info("Сначала добавьте свой магазин на странице «Мой магазин».")
    st.stop()

project_options = {
    f"{item['name']} · {item['id'][:8]}": item["id"] for item in projects
}
project_name = st.selectbox("Магазин для анализа", list(project_options))
project_id = project_options[project_name]

try:
    health = get_json(f"/api/v1/projects/{project_id}/source-health", api)
except ApiError as exc:
    st.error(f"Не удалось загрузить список подключённых сайтов: {exc}")
    st.stop()
try:
    profile = get_json(f"/api/v1/projects/{project_id}/business-profile", api)
except ApiError:
    profile = {}

business_name = profile.get("business_name") or project_name.split(" · ")[0]
country_code = (profile.get("country") or "").upper()
country_name = COUNTRY_NAMES.get(country_code, country_code or "не указана")
currency = profile.get("currency") or "не указана"
own_sources = [row for row in health if row["source_role"] == "own"]
competitor_sources = [row for row in health if row["source_role"] != "own"]

st.caption(
    "Один проект — это рабочее пространство вашего магазина. Здесь мы сравниваем его "
    "товары и цены с сайтами конкурентов."
)
st.subheader(f"Ваш магазин: {business_name}")
market_columns = st.columns(2)
market_columns[0].metric("Страна", country_name)
market_columns[1].metric("Валюта", currency)

description = profile.get("business_description")
audience = profile.get("target_audience")
if description:
    st.write(description)
if audience:
    st.caption(f"Для кого: {audience}")
if not description and not audience:
    st.info("Добавьте описание бизнеса и покупателей на странице «Мой магазин».")

own_url = profile.get("store_url") or (own_sources[0]["base_url"] if own_sources else None)
if own_url:
    st.caption(f"Сайт магазина: {own_url}")

st.subheader("Добавить сайт конкурента")
with st.form("add_competitor"):
    name = st.text_input("Как назвать конкурента?", placeholder="Например, Магазин «Кожа»")
    url = st.text_input("Адрес сайта", placeholder="https://example.ru")
    with st.expander("Дополнительные настройки сбора"):
        path_scope = st.text_input(
            "Раздел сайта (необязательно)",
            placeholder="/catalog",
            help="Оставьте пустым для всего сайта. Например, /catalog ограничит сбор каталогом.",
        )
        delay = st.number_input(
            "Пауза между обращениями к сайту, секунд",
            min_value=0.0,
            max_value=60.0,
            value=1.0,
            help=(
                "Пауза снижает нагрузку на сайт. Оставьте значение по умолчанию, "
                "если не знаете, что выбрать."
            ),
        )
    permission = st.checkbox("Я проверил правила сайта и могу собирать открытые данные.")
    confirmed = st.checkbox("Я проверил правильность названия и адреса сайта.")
    submitted = st.form_submit_button("Добавить конкурента")

if submitted and not (name.strip() and url.strip()):
    st.warning("Укажите название и адрес сайта.")
elif submitted and not (permission and confirmed):
    st.warning("Подтвердите проверку правил сайта, названия и адреса.")
elif submitted:
    try:
        post_json(
            f"/api/v1/projects/{project_id}/sources/competitors",
            api,
            {
                "display_name": name.strip(),
                "base_url": url.strip(),
                "path_scope": path_scope.strip(),
                "rate_limit_seconds": delay,
                "terms_review_status": "reviewed_allowed",
            },
        )
        st.session_state["competitor_added_message"] = f"Конкурент «{name.strip()}» добавлен."
        st.rerun()
    except ApiError as exc:
        st.error(f"Не удалось добавить сайт: {exc}")

if message := st.session_state.pop("competitor_added_message", None):
    st.success(message)

with st.expander("Добавить демо-сайты"):
    st.write(
        "Это подготовленные демонстрационные магазины с товарами. Добавьте их, чтобы увидеть, "
        "как каталог и сравнение выглядят до подключения реальных конкурентов."
    )
    if st.button("Добавить демо-сайты"):
        added = 0
        for demo_name, demo_url in DEMO:
            try:
                post_json(
                    f"/api/v1/projects/{project_id}/sources/competitors",
                    api,
                    {
                        "display_name": demo_name,
                        "base_url": demo_url,
                        "path_scope": "/catalog",
                        "rate_limit_seconds": 0.2,
                        "terms_review_status": "reviewed_allowed",
                    },
                )
                added += 1
            except ApiError:
                continue
        st.success(f"Добавлено демо-сайтов: {added}.")
        st.rerun()

st.subheader("Собрать товары и цены")
st.write(
    "Сбор проверит сайт вашего магазина и все подключённые сайты конкурентов, "
    "найдёт открытые карточки товаров и сохранит обнаруженные цены."
)
if not own_sources:
    st.warning("Сначала подключите сайт своего магазина на странице «Мой магазин».")
elif not competitor_sources:
    st.info("Добавьте сайт конкурента выше. Сбор проверит ваш магазин и конкурентов вместе.")
else:
    st.write("Будут проверены:")
    st.markdown("\n".join(
        f"- **{row['source_title']}** — "
        f"{'ваш магазин' if row['source_role'] == 'own' else 'конкурент'}"
        for row in [*own_sources, *competitor_sources]
    ))

if st.button("Собрать товары и цены", type="primary", disabled=not own_sources):
    try:
        with st.spinner("Проверяю подключённые сайты и собираю карточки товаров…"):
            st.session_state[f"sync_result:{project_id}"] = post_json(
                f"/api/v1/projects/{project_id}/sync", api, {}, timeout=600.0
            )
        st.rerun()
    except ApiError as exc:
        st.error(f"Сбор не завершился: {exc}")

result = st.session_state.get(f"sync_result:{project_id}")
if result is not None:
    st.subheader("Результат последнего сбора")
    metric_columns = st.columns(3)
    metric_columns[0].metric("Карточек обработано", result["total_listings"])
    metric_columns[1].metric("Сайтов с ошибкой", result["failed_sources"])
    metric_columns[2].metric("Сайтов проверено", len(result["outcomes"]))
    st.dataframe(
        [
            {
                "Сайт": row["source_title"],
                "Итог": "проверен" if row["ok"] else "не удалось проверить",
                "Страниц просмотрено": row["pages_found"],
                "Новых товаров": row["listings_created"],
                "Обновлено товаров": row["listings_updated"],
                "Изменилось цен": row["snapshots_created"],
                "Пояснение": row["error"] or "",
            }
            for row in result["outcomes"]
        ],
        hide_index=True,
    )

st.subheader("Подключённые сайты")
st.caption(
    "Список загружается при открытии страницы и обновляется после добавления сайта или сбора."
)
if not health:
    st.info("Пока не подключены сайты. Добавьте свой магазин и хотя бы одного конкурента.")
else:
    status_names = {"draft": "добавлен", "active": "в работе", "paused": "приостановлен"}
    job_names = {
        "completed": "сбор завершён",
        "failed": "сбор завершился с ошибкой",
        "cancelled": "сбор остановлен",
    }
    st.dataframe(
        [
            {
                "Сайт": row["source_title"],
                "Это": "ваш магазин" if row["source_role"] == "own" else "конкурент",
                "Подключение": status_names.get(row["status"], row["status"]),
                "Товаров найдено": row["listings"],
                "Последний сбор": job_names.get(row["last_job_status"], "ещё не запускался"),
                "Пояснение": row["last_error"] or "",
            }
            for row in health
        ],
        hide_index=True,
    )
