"""Показывает частые темы отзывов, объём выборки и ссылки на отзывы."""

import streamlit as st
from utils.api import ApiError, get_json, post_json

ASPECT_TITLES = {
    "leather_quality": "Качество кожи",
    "embossing_quality": "Качество тиснения",
    "production_time": "Срок изготовления",
    "matches_layout": "Соответствие макету",
    "packaging": "Упаковка",
    "communication": "Общение",
    "delivery": "Доставка",
    "price": "Цена",
}

ASPECT_HELP = {
    "leather_quality": "толщина, запах и износ кожи",
    "embossing_quality": "чёткость тиснения и гравировки",
    "production_time": "уложились ли в обещанный срок",
    "matches_layout": "совпало ли изделие с согласованным макетом",
    "packaging": "коробка, плёнка, подарочная упаковка",
    "communication": "как отвечал менеджер",
    "delivery": "курьер, почта, срок доставки",
    "price": "соответствие цены и качества",
}

st.caption(
    "Что покупатели говорят об изделиях: частые проблемы и преимущества по аспектам. "
    "Все доли считает Python по собранным отзывам; размер выборки и оговорка — рядом с числами."
)

api = st.session_state.api_url

try:
    projects = get_json("/api/v1/projects", api)
except ApiError as exc:
    st.error(f"Список проектов недоступен: {exc}")
    st.stop()

if not projects:
    st.info("Проектов пока нет. Создайте его на странице «Исследование цен».")
    st.stop()

project_names = {f"{item['name']} · {item['id'][:8]}": item["id"] for item in projects}
project_label = st.selectbox("Проект", list(project_names))
project_id = project_names[project_label]

try:
    health = get_json(f"/api/v1/projects/{project_id}/source-health", api)
except ApiError as exc:
    st.error(f"Источники недоступны: {exc}")
    st.stop()

sources = [row for row in health if row["listings"] > 0]
st.subheader("Сбор отзывов")
st.caption(
    "Отзывы собираются с тех же страниц, что и каталог: адрес каждого отзыва ведёт "
    "на карточку товара с якорем, поэтому источник открывается."
)

if sources:
    columns = st.columns(min(len(sources), 4))
    for index, source in enumerate(sources):
        with columns[index % len(columns)]:
            if st.button(
                f"Собрать отзывы: {source['source_title']}",
                key=f"reviews-{source['source_id']}",
                icon=":material/rate_review:",
            ):
                try:
                    summary = post_json(
                        f"/api/v1/projects/{project_id}/reviews/sources/"
                        f"{source['source_id']}/ingest",
                        api,
                        {},
                        timeout=180.0,
                    )
                    st.success(
                        f"Готово: страниц {summary['pages_fetched']}, отзывов "
                        f"{summary['reviews_created']} новых / {summary['reviews_updated']} "
                        f"обновлено, аспектов {summary['insights']}"
                    )
                    if summary["untrusted_reviews"]:
                        st.warning(
                            f"Отзывов с текстом, похожим на инструкцию модели: "
                            f"{summary['untrusted_reviews']}. Они сохранены как данные "
                            f"и помечены, аспекты из них не извлекаются."
                        )
                    if summary["errors"]:
                        st.warning(f"Ошибок при сборе: {len(summary['errors'])}")
                except ApiError as exc:
                    st.error(f"Не удалось собрать отзывы: {exc}")
else:
    st.warning("У источников ещё нет карточек. Сначала соберите каталог на странице «Конкуренты».")

controls = st.columns([1, 1, 1])
with controls[0]:
    source_filter = st.selectbox(
        "Источник выборки", ["все", *[row["source_title"] for row in sources]], key="rev-source"
    )
with controls[1]:
    aspect_filter = st.selectbox(
        "Аспект в списке отзывов", ["все", *ASPECT_TITLES], key="rev-aspect",
        format_func=lambda value: ASPECT_TITLES.get(value, "все"),
    )
with controls[2]:
    low_only = st.checkbox("Только оценки 1–2", key="rev-low")

source_ids = {row["source_title"]: row["source_id"] for row in sources}
summary_params: dict[str, object] = {}
list_params: dict[str, object] = {"limit": 300}
if source_filter != "все":
    summary_params["source_id"] = source_ids[source_filter]
    list_params["source_id"] = source_ids[source_filter]
if aspect_filter != "все":
    list_params["aspect"] = aspect_filter
if low_only:
    list_params["rating_max"] = 2

try:
    summary = get_json(
        f"/api/v1/projects/{project_id}/reviews/summary", api, summary_params
    )
except ApiError as exc:
    st.error(f"Сводка недоступна: {exc}")
    st.stop()

sample = summary["sample"]
metrics = st.columns(4)
metrics[0].metric("Отзывов в выборке", sample["reviews_total"])
metrics[1].metric("Источников", len(sample["sources"]))
metrics[2].metric("Проблемных аспектов", len(summary["problems"]))
metrics[3].metric("Аспектов с преимуществами", len(summary["strengths"]))

period = (
    f"{sample['date_from']} — {sample['date_to']}"
    if sample["date_from"] and sample["date_to"]
    else "период не указан"
)
st.subheader("Выборка отзывов")
st.info(
    f"**{sample['reviews_total']} отзывов**, источники: "
    f"{', '.join(f'{name} ({count})' for name, count in sample['sources'].items()) or '—'}; "
    f"период: {period}. {summary['caveat']}"
)
if sample["synthetic"]:
    st.warning(
        "Корпус отзывов синтетический: это демонстрационные данные проекта, "
        "а не сообщения реальных покупателей."
    )

st.subheader("Частые проблемы")
if not summary["problems"]:
    st.info("В выборке нет аспектов с негативными упоминаниями.")
else:
    st.dataframe(
        [
            {
                "Аспект": ASPECT_TITLES.get(item["aspect"], item["aspect"]),
                "О чём": ASPECT_HELP.get(item["aspect"], ""),
                "Отзывов с проблемой": item["problems"],
                "Доля выборки, %": item["problem_share"],
                "Упоминают всего": item["reviews_mentioning"],
                "Доля упоминаний, %": item["mention_share"],
            }
            for item in summary["problems"]
        ],
        hide_index=True,
    )

st.subheader("Сильные стороны")
if not summary["strengths"]:
    st.info("В выборке нет аспектов с перевесом положительных упоминаний.")
else:
    st.dataframe(
        [
            {
                "Аспект": ASPECT_TITLES.get(item["aspect"], item["aspect"]),
                "Отзывов с преимуществом": item["strengths"],
                "Доля выборки, %": round(item["strengths"] * 100 / sample["reviews_total"], 1)
                if sample["reviews_total"]
                else 0.0,
                "Упоминают всего": item["reviews_mentioning"],
            }
            for item in summary["strengths"]
        ],
        hide_index=True,
    )

if summary["aspects"]:
    st.subheader("Все аспекты выборки")
    st.dataframe(
        [
            {
                "Аспект": ASPECT_TITLES.get(item["aspect"], item["aspect"]),
                "Проблемы": item["problems"],
                "Преимущества": item["strengths"],
                "Упоминают отзывов": item["reviews_mentioning"],
                "Доля упоминаний, %": item["mention_share"],
            }
            for item in summary["aspects"]
        ],
        hide_index=True,
    )

st.subheader("Отзывы-основания")
evidence_aspects = [item for item in summary["aspects"] if item["evidence"]]
if not evidence_aspects:
    st.info(
        "Отзывов-оснований нет. Соберите отзывы кнопкой выше: каждый аспект должен "
        "ссылаться на конкретный отзыв, иначе это не insight, а догадка."
    )
else:
    labels = {
        f"{ASPECT_TITLES.get(item['aspect'], item['aspect'])} · "
        f"{item['problems']} проблем из {item['reviews_mentioning']}": item
        for item in evidence_aspects
    }
    chosen = st.selectbox("Аспект", list(labels))
    item = labels[chosen]
    st.caption(
        f"Показаны первые {len(item['evidence'])} из {item['evidence_total']} отзывов, "
        f"где упомянут этот аспект."
    )
    for evidence in item["evidence"]:
        rating = f"{evidence['rating']} из 5" if evidence["rating"] else "оценка не указана"
        mark = "проблема" if evidence["sentiment"] == "negative" else "преимущество"
        st.markdown(
            f"- **{evidence['source_title']}**, {evidence['review_date']}, {rating} · {mark} — "
            f"{evidence['quote']}  \n"
            f"  [открыть отзыв на странице товара]({evidence['source_url']})"
        )

st.subheader("Список отзывов")
try:
    reviews = get_json(f"/api/v1/projects/{project_id}/reviews", api, list_params)
except ApiError as exc:
    st.error(f"Список отзывов недоступен: {exc}")
    st.stop()

st.caption(
    f"Показано {reviews['total']} отзывов из выборки {reviews['sample']['reviews_total']}. "
    "Текст обезличен: контакты и ссылки на профили вырезаны при сохранении."
)
if not reviews["items"]:
    st.info("Под выбранные фильтры отзывов нет.")
else:
    st.dataframe(
        [
            {
                "Дата": item["review_date"],
                "Источник": item["source_title"],
                "Товар": item["listing_title"] or "—",
                "Оценка": item["rating"],
                "Аспекты": ", ".join(
                    f"{ASPECT_TITLES.get(aspect, aspect)} ({sentiment})"
                    for aspect, sentiment in item["aspects"]
                )
                or "—",
                "Помечен": ", ".join(item["untrusted_flags"]) or "",
                "Отзыв": item["text"][:200],
            }
            for item in reviews["items"]
        ],
        hide_index=True,
    )
    review_labels = {
        f"{item['review_date']} · {item['source_title']} · {item['external_review_id']}": item
        for item in reviews["items"]
    }
    chosen_review = st.selectbox("Открыть отзыв", list(review_labels))
    item = review_labels[chosen_review]
    st.markdown(f"**Текст:** {item['text']}")
    st.markdown(f"**Источник:** [открыть страницу с отзывом]({item['source_url']})")
    if item["untrusted_flags"]:
        st.warning(
            "В тексте есть признаки инструкции модели: "
            f"{', '.join(item['untrusted_flags'])}. Текст хранится как данные и не исполняется."
        )

st.caption(
    "Частота проблем: доля отзывов выборки, где упомянут аспект. "
    "Это не доля всех покупателей: выборка ограничена источниками и периодом выше."
)
