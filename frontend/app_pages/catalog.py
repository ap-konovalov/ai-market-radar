"""Показывает товары, цены и сведения об их сборе с сайтов."""

import streamlit as st
from utils.api import ApiError, get_json

PRICE_TYPES = {
    "regular": "Обычная цена",
    "sale": "Цена по акции",
    "from": "Цена от",
    "unknown": "Тип цены не определён",
}
AVAILABILITY = {
    "in_stock": "В наличии",
    "out_of_stock": "Нет в наличии",
    "preorder": "Предзаказ",
    "made_to_order": "Под заказ",
    "unknown": "Наличие не указано",
}
METHODS = {
    "json_ld": "Структурированные сведения о товаре на странице",
    "microdata": "Сведения о товаре, встроенные в HTML страницы",
    "html": "Поиск названия и цены в разметке страницы",
    "manual": "Добавлено вручную",
}
FIELD_TITLES = {
    "title": "название",
    "description": "описание",
    "brand": "бренд",
    "gtin": "штрихкод GTIN",
    "sku": "артикул магазина",
    "mpn": "артикул производителя",
    "category": "категория",
    "images": "изображения",
    "price": "цена",
    "currency": "валюта",
    "original_price": "цена до скидки",
    "availability": "наличие",
    "production_time_days": "срок изготовления",
}

st.caption(
    "Здесь показаны товары и последние цены, найденные при проверке вашего сайта "
    "и сайтов конкурентов. Сбор запускается на странице «Сайты конкурентов»."
)
api = st.session_state.api_url

try:
    projects = get_json("/api/v1/projects", api)
except ApiError as exc:
    st.error(f"Не удалось загрузить магазины: {exc}")
    st.stop()

if not projects:
    st.info("Сначала добавьте магазин на странице «Мой магазин».")
    st.stop()

project_names = {f"{item['name']} · {item['id'][:8]}": item["id"] for item in projects}
project_label = st.selectbox(
    "Магазин для анализа",
    list(project_names),
    help="Один проект — рабочее пространство одного магазина. В нём собраны сайт магазина и сайты конкурентов.",
)
project_id = project_names[project_label]

try:
    sources = get_json(f"/api/v1/projects/{project_id}/sources", api)
except ApiError as exc:
    st.error(f"Не удалось загрузить список сайтов: {exc}")
    st.stop()

source_labels = {
    item["display_name"]: f"{'Ваш магазин' if item['source_type'] == 'own_store' else 'Конкурент'} — {item['display_name']}"
    for item in sources
}
source_choice = st.selectbox("Показать товары с сайта", ["Все сайты", *source_labels.values()])
limit = st.selectbox("Максимум товаров", [50, 100, 200, 500], index=2)
params: dict[str, object] = {"limit": limit}
if source_choice != "Все сайты":
    selected_name = source_choice.split(" — ", maxsplit=1)[1]
    params["source_id"] = next(item["id"] for item in sources if item["display_name"] == selected_name)

try:
    catalog = get_json(f"/api/v1/projects/{project_id}/catalog", api, params)
except ApiError as exc:
    st.error(f"Не удалось загрузить товары: {exc}")
    st.stop()

if not catalog["items"]:
    st.info("Товаров пока нет. Запустите сбор на странице «Сайты конкурентов».")
    st.stop()

st.metric("Найдено товаров", catalog["total"])
rows = []
for item in catalog["items"]:
    role = "Ваш магазин" if item["source_role"] == "own" else "Конкурент"
    price = f"{item['price']} {item['currency']}" if item["price"] else "Не найдена"
    captured = (item["captured_at"] or "")[:10] or "—"
    rows.append(
        {
            "Товар": item["title"],
            "Сайт": f"{role} — {item['source_title']}",
            "Цена": price,
            "Тип цены": PRICE_TYPES.get(item["price_type"], "Не определён"),
            "Наличие": AVAILABILITY.get(item["availability"], "Не указано"),
            "Последняя проверка": captured,
        }
    )
st.dataframe(rows, hide_index=True, use_container_width=True)

st.subheader("Подробности о товаре")
labels = {f"{item['title']} · {item['source_title']}": item for item in catalog["items"]}
chosen = st.selectbox("Выберите товар", list(labels))
item = labels[chosen]
left, right = st.columns(2)
with left:
    st.write(f"**Цена:** {item['price'] or 'не найдена'} {item['currency']}")
    if item["original_price"]:
        st.write(f"**Цена до скидки:** {item['original_price']} {item['currency']}")
    st.write(f"**Наличие:** {AVAILABILITY.get(item['availability'], 'Не указано')}")
    if item["production_time_days"] is not None:
        st.write(f"**Срок изготовления:** {item['production_time_days']} дн.")
    st.link_button("Открыть страницу товара на сайте", item["product_url"])
with right:
    if item["missing_fields"]:
        missing = ", ".join(FIELD_TITLES.get(name, name) for name in item["missing_fields"])
        st.info(f"Не удалось найти: {missing}. Поэтому часть данных может быть недоступна для сравнения.")
    else:
        st.success("Основные данные о товаре найдены.")

with st.expander("Как система нашла и оценила данные"):
    method = METHODS.get(item["method"], "Способ не указан")
    st.write(f"**Как прочитана страница:** {method}.")
    if item["confidence"] is not None:
        score = float(item["confidence"])
        st.write(f"**Внутренняя оценка карточки:** {score:.0%}.")
        st.caption(
            "Это техническая оценка способа извлечения и заполненности карточки, "
            "а не вероятность того, что цена верна. Сравните цену с исходной страницей по ссылке."
        )
    if item["field_sources"]:
        st.write("**Откуда система прочитала отдельные поля:**")
        st.dataframe(
            [
                {"Поле": FIELD_TITLES.get(name, name), "Разметка страницы": source}
                for name, source in item["field_sources"].items()
            ],
            hide_index=True,
            use_container_width=True,
        )
    if item["notes"]:
        st.write("**Примечания системы:**")
        for note in item["notes"]:
            st.write(f"- {note}")
