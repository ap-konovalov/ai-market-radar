"""Показывает цены конкурентов, их изменения и недостающие товары."""

from datetime import datetime
from decimal import Decimal

import streamlit as st
from utils.api import ApiError, get_json
from utils.links import browser_url

st.title("Сравнение с рынком")
st.caption(
    "Посмотрите, как ваши цены соотносятся с предложениями конкурентов, "
    "что изменилось и какие товары стоит проверить."
)

api = st.session_state.api_url

try:
    projects = get_json("/api/v1/projects", api)
except ApiError as exc:
    st.error(f"Не удалось загрузить список магазинов: {exc}")
    st.stop()

if not projects:
    st.info("Сначала создайте рабочее пространство на странице «Мой магазин».")
    st.stop()

projects.sort(key=lambda item: item["created_at"], reverse=True)
project_names = {item["name"]: item["id"] for item in projects}
project_label = st.selectbox("Ваш магазин", list(project_names))
project_id = project_names[project_label]

try:
    report = get_json(f"/api/v1/projects/{project_id}/analytics/benchmark", api)
except ApiError as exc:
    st.error(f"Не удалось загрузить сравнение: {exc}")
    st.stop()

price_items = report["price"]
skipped_items = report["skipped"]

category_names = {
    group["slug"]: group["name"] for group in report["coverage"]["by_category"]
}
category_slugs = sorted(
    {
        item["category_slug"]
        for item in [*price_items, *skipped_items]
        if item["category_slug"]
    }
)
category_labels = {"Все категории": None}
for slug in category_slugs:
    category_labels[category_names.get(slug, slug.replace("_", " ").title())] = slug
category = st.selectbox("Категория товаров", list(category_labels))

selected_items = []
for item in price_items:
    if category_labels[category] and item["category_slug"] != category_labels[category]:
        continue
    selected_items.append(item)

selected_skipped = [
    item
    for item in skipped_items
    if not category_labels[category] or item["category_slug"] == category_labels[category]
]


def money(value: str | None, currency: str) -> str:
    """Показывает цену с разделителями разрядов и знаком валюты."""
    if value is None:
        return "цена не указана"
    symbols = {"RUB": "₽", "USD": "$", "EUR": "€", "KZT": "₸"}
    amount = f"{Decimal(value):,.0f}".replace(",", " ")
    return f"{amount} {symbols.get(currency, currency)}"


def reason_label(code: str) -> str:
    """Объясняет простыми словами, почему товар не сравнивается и что проверить."""
    labels = {
        "no_pair": "Не нашли такой товар у конкурентов. Проверьте, собраны ли их сайты.",
        "not_confirmed": (
            "Товары ещё не подтверждены как пара. "
            "Проверьте их на странице «Сравнение товаров»."
        ),
        "stale": "Цена давно не обновлялась. Повторите сбор сайта.",
        "from_price": "На сайте указана цена «от…», точную сумму сравнить нельзя.",
        "missing_price": "На странице не удалось найти цену.",
        "currency_mismatch": "Цены указаны в разных валютах, поэтому сравнение было бы неверным.",
        "too_few_competitors": "Слишком мало предложений конкурентов для сравнения.",
    }
    return labels.get(code, code)


def product_details(item: dict) -> None:
    """Раскрывает сроки, способ сравнения и ссылки на карточки товаров."""
    relation_text = (
        "Сравниваются товары с похожими важными характеристиками. "
        "Это ориентир по цене, а не утверждение, что изделия одинаковые."
        if item["relation"] == "comparable"
        else "Это один и тот же товар по его идентификатору."
    )
    st.caption(relation_text)

    offers = [item["own_offer"], *item["competitor_offers"]]
    for offer in offers:
        role = "Ваш магазин" if offer["source_role"] == "own" else offer["source_title"]
        freshness = "" if offer["fresh"] else " · цена давно не обновлялась"
        details = f"{role}: {money(offer['price'], offer['currency'])}{freshness}"
        if offer["production_time_days"] is not None:
            details += f" · изготовление: {offer['production_time_days']} дн."
        st.markdown(f"- {details} · [открыть карточку]({browser_url(offer['source_url'])})")


st.subheader("Цены на ваши товары")
st.caption(
    "Типичная цена — середина цен конкурентов: половина предложений дешевле, "
    "половина дороже. Диапазон показывает цены от самой низкой до самой высокой."
)
if any(item["single_source"] for item in selected_items):
    st.caption("Если найден только один конкурент, его цена не описывает весь рынок.")

if not selected_items:
    if price_items:
        st.info("По этой категории товаров нет. Выберите «Все категории».")
    else:
        st.info(
            "Пока нечего сравнивать. Соберите товары конкурентов и подтвердите пары "
            "на странице «Сравнение товаров»."
        )
else:
    above = sum(item["position"] == "above_median" for item in selected_items)
    at_level = sum(item["position"] == "at_median" for item in selected_items)
    below = sum(item["position"] == "below_median" for item in selected_items)
    stats = st.columns(3)
    stats[0].metric("Товаров для сравнения", len(selected_items))
    stats[1].metric("Вы дороже конкурентов", above)
    stats[2].metric("Вы дешевле конкурентов", below)

    if at_level:
        st.caption(f"Ещё {at_level} товар(а) продаются примерно по обычной цене конкурентов.")

    for item in selected_items:
        position = {
            "above_median": "Ваша цена выше цены конкурентов",
            "at_median": "Ваша цена примерно на уровне конкурентов",
            "below_median": "Ваша цена ниже цены конкурентов",
        }.get(item["position"], "Сравнение цен")
        currency = item["own_offer"]["currency"]
        comparison_label = (
            "Цена найденного конкурента"
            if item["single_source"]
            else "Типичная цена конкурентов"
        )
        with st.container(border=True):
            st.markdown(f"**{item['title']}**")
            st.caption(position)
            price_cols = st.columns(2)
            price_cols[0].metric("Ваша цена", money(item["own_price"], currency))
            price_cols[1].metric(
                comparison_label,
                money(item["median_competitor_price"], currency),
            )
            if item["single_source"]:
                st.write(
                    "Предложение найдено у одного конкурента: "
                    f"{money(item['min_competitor_price'], currency)}"
                )
            else:
                st.write(
                    "Цены конкурентов: "
                    f"от {money(item['min_competitor_price'], currency)} "
                    f"до {money(item['max_competitor_price'], currency)}"
                )
            with st.expander("Сроки и ссылки на товары"):
                product_details(item)

st.subheader("Изменения цен")
changed = [row for row in report["history"] if row["changed"] or row["price_type_changed"]]
if not changed:
    st.info("Изменений пока нет. Они появятся после повторного сбора, если цена изменится.")
else:
    with st.expander(f"Посмотреть, что изменилось · {len(changed)} карточек"):
        series = {
            f"{row['title']} · {row['source_title']}": {
                point["captured_at"][:10]: float(point["price"])
                for point in row["points"]
                if point["price"] is not None
            }
            for row in changed
        }
        st.line_chart(series, height=280)
        st.caption(
            "График показывает цену на дату сбора. По ссылке можно проверить карточку товара."
        )
        for row in changed:
            change = row["net_change"]
            summary = f"{row['title']} · {row['source_title']}"
            if change:
                summary += f" · изменение за период: {change}"
            if row["price_type_changed"]:
                summary += " · цену стали указывать иначе, например «от…» вместо точной суммы"
            st.markdown(f"- {summary} · [открыть карточку]({browser_url(row['source_url'])})")

st.subheader("Сколько ваших товаров удалось сравнить")
coverage = report["coverage"]
st.progress(
    min(coverage["rate"] / 100, 1.0),
    text=f"{coverage['covered']} из {coverage['own_total']} товаров можно сравнить "
    "с предложениями конкурентов",
)
st.caption("Чем больше сопоставимых предложений найдено, тем надёжнее общая картина рынка.")

gaps = report["assortment"]
gap_items = [*gaps["categories"], *gaps["products"]]
st.subheader("Что есть у конкурентов, но не найдено у вас")
if not gap_items:
    st.info("В текущих данных таких товаров и категорий не найдено.")
else:
    st.caption(
        "Это повод проверить спрос и свои возможности. Само наличие товара у конкурентов "
        "ещё не означает, что его стоит добавлять."
    )
    with st.expander(f"Посмотреть возможные направления · {len(gap_items)}"):
        for item in gap_items:
            label = item["label"]
            price_range = (
                " · цены на сайтах от "
                f"{Decimal(item['min_price']):,.0f}".replace(",", " ")
                + " до "
                + f"{Decimal(item['max_price']):,.0f}".replace(",", " ")
                if item["min_price"] is not None and item["max_price"] is not None
                else ""
            )
            st.markdown(
                f"**{label}** · встречается у {item['competitor_count']} конкурентов "
                f"({', '.join(item['competitors'])}){price_range}"
            )
            for example in item["examples"][:3]:
                example_price = f"{Decimal(example['price']):,.0f}".replace(",", " ")
                st.markdown(
                    f"- {example['title']} · цена {example_price} "
                    f"· [открыть карточку]({browser_url(example['url'])})"
                )

if selected_skipped:
    reason_counts: dict[str, int] = {}
    for item in selected_skipped:
        reason = item["reason_code"]
        reason_counts[reason] = reason_counts.get(reason, 0) + 1
    with st.expander(f"Почему часть товаров не попала в сравнение · {len(selected_skipped)}"):
        st.caption(
            "Например, товары ещё не связаны между собой, цена давно не обновлялась "
            "или у конкурента не указана точная стоимость."
        )
        for reason, count in sorted(reason_counts.items(), key=lambda pair: -pair[1]):
            st.markdown(f"- {reason_label(reason)} · {count} товаров")
        st.write("Список товаров:")
        for item in selected_skipped:
            title = item["title"] or "Товар без названия"
            st.markdown(f"- **{title}** — {reason_label(item['reason_code'])}")

generated_at = datetime.fromisoformat(report["generated_at"].replace("Z", "+00:00"))
st.caption(f"Данные собраны: {generated_at:%d.%m.%Y %H:%M}")
