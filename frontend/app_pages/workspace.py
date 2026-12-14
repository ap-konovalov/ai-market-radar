"""Позволяет заполнить сведения о магазине и проекте."""

import streamlit as st
from utils.api import ApiError, get_json, post_json

st.caption(
    "С чего начинается работа: описание бизнеса и адрес своего магазина. "
    "Остальные страницы используют этот профиль как точку отсчёта для сравнения с конкурентами."
)

api = st.session_state.api_url

try:
    projects = get_json("/api/v1/projects", api)
except ApiError as exc:
    st.error(f"Список проектов недоступен: {exc}")
    st.stop()

names = {f"{item['name']} · {item['id'][:8]}": item for item in projects}
new_name = st.text_input(
    "Новый проект", placeholder="Например: Демо-мастерская",
    help="Один проект — один магазин. Позже можно создать второй и сравнивать их отдельно.",
)
if st.button("Создать проект", icon=":material/add_circle:", disabled=not new_name.strip()):
    try:
        created = post_json("/api/v1/projects", api, {"name": new_name.strip()})
        st.success(f"Создан проект «{created['name']}» ({created['id'][:8]}…).")
        st.rerun()
    except ApiError as exc:
        st.error(f"Не удалось создать проект: {exc}")

if not names:
    st.info("Проектов пока нет — создайте первый выше.")
    st.stop()

label = st.selectbox("Проект", list(names))
project = names[label]
project_id = project["id"]

st.subheader("Описание бизнеса")

profile = None
try:
    profile = get_json(f"/api/v1/projects/{project_id}/business-profile", api)
except ApiError:
    profile = None

st.caption(
    "Анкета — то, что бизнес говорит о себе. Её видит отчёт: "
    "она объясняет, с чем именно мы сравниваем."
)

with st.form("profile"):
    columns = st.columns(2)
    business_name = columns[0].text_input(
        "Название магазина", value=(profile or {}).get("business_name") or project["name"]
    )
    store_url = columns[1].text_input(
        "Адрес магазина (URL)",
        value=(profile or {}).get("store_url") or "",
        placeholder="http://own-store",
        help="Для демо-сайтов адрес резолвится внутри docker-сети.",
    )
    country, language, currency = st.columns(3)
    country_value = country.text_input("Страна", value=(profile or {}).get("country") or "RU")
    language_value = language.text_input("Язык", value=(profile or {}).get("language") or "ru")
    currency_value = currency.text_input("Валюта", value=(profile or {}).get("currency") or "RUB")
    description = st.text_area(
        "Что делаете и для кого",
        value=(profile or {}).get("business_description") or "",
        height=100,
    )
    audience = st.text_area(
        "Целевая аудитория", value=(profile or {}).get("target_audience") or "", height=80
    )
    categories = st.text_input(
        "Интересующие категории (через запятую)",
        value=", ".join((profile or {}).get("categories_of_interest") or []),
    )
    goals = st.text_input(
        "Бизнес-цели (через запятую)",
        value=", ".join((profile or {}).get("business_goals") or []),
    )
    submitted = st.form_submit_button("Сохранить описание", type="primary")

if submitted:
    payload = {
        "business_name": business_name.strip() or project["name"],
        "store_url": store_url.strip() or None,
        "country": (country_value.strip() or "RU")[:2].upper(),
        "language": (language_value.strip() or "ru")[:5].lower(),
        "currency": (currency_value.strip() or "RUB")[:3].upper(),
        "business_description": description.strip() or None,
        "target_audience": audience.strip() or None,
        "categories_of_interest": [item.strip() for item in categories.split(",") if item.strip()],
        "business_goals": [item.strip() for item in goals.split(",") if item.strip()],
    }
    try:
        post_json(f"/api/v1/projects/{project_id}/business-profile", api, payload)
        st.success("Описание сохранено.")
        st.rerun()
    except ApiError as exc:
        st.error(f"Не удалось сохранить описание: {exc}")

st.subheader("Свой магазин как источник")
sources = get_json(f"/api/v1/projects/{project_id}/sources", api)
own = [item for item in sources if item["source_type"] == "own_store"]
if own:
    for source in own:
        st.markdown(
            f"- **{source['display_name']}** — {source['base_url']}, "
            f"граница обхода: `{source.get('path_scope') or 'весь сайт'}`"
        )
    st.caption("Конкуренты подключаются на странице «Sources»: там же границы обхода и сбор.")
else:
    st.warning(
        "Источник «свой магазин» не подключён. Добавьте адрес из анкеты — "
        "без него каталог и цены собирать некуда."
    )
    if st.button("Добавить свой магазин из анкеты", icon=":material/storefront:"):
        url = store_url.strip() or "http://own-store"
        try:
            post_json(
                f"/api/v1/projects/{project_id}/sources/store",
                api,
                {"display_name": business_name.strip() or "Свой магазин", "base_url": url},
            )
            st.success(f"Источник {url} добавлен.")
            st.rerun()
        except ApiError as exc:
            st.error(f"Не удалось добавить источник: {exc}")
