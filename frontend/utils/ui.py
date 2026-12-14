"""Содержит общие элементы оформления страниц приложения."""

import streamlit as st

from utils.api import ApiError, get_json


def select_project(api_url: str, *, key: str = "project") -> str | None:
    """Выбор проекта в начале страницы. `None` — проектов нет, вызывающий показывает подсказку."""
    try:
        projects = get_json("/api/v1/projects", api_url)
    except ApiError as exc:
        st.error(f"Список проектов недоступен: {exc}")
        st.stop()

    if not projects:
        st.info("Проектов пока нет. Создайте его на странице «Workspace».")
        return None

    names = {f"{item['name']} · {item['id'][:8]}": item["id"] for item in projects}
    label = st.selectbox("Проект", list(names), key=key)
    return names[label]


def share_chart(rows: list[dict], value_key: str = "share", label_key: str = "label") -> None:
    """Показывает доли тем в отзывах на горизонтальной диаграмме."""
    if not rows:
        return
    data = {row[label_key]: row[value_key] for row in rows}
    st.bar_chart(data, horizontal=True, height=28 * len(data) + 60)


REASON_TITLES = {
    "no_pair": "нет пары «свой ↔ конкурент»",
    "not_confirmed": "сопоставление не подтверждено",
    "stale": "цена устарела",
    "from_price": "цена «от…» не сравнивается",
    "missing_price": "цена неизвестна",
    "currency_mismatch": "разные валюты",
    "too_few_competitors": "мало конкурентных предложений",
}

POSITION_TITLES = {
    "below_median": "ниже медианы",
    "at_median": "на уровне медианы",
    "above_median": "выше медианы",
}

RELATION_TITLES = {"exact": "точное", "comparable": "сопоставимое"}

STATUS_TITLES = {
    "draft": "черновик",
    "reviewed": "проверено",
    "approved": "принято",
    "rejected": "отклонено",
}
