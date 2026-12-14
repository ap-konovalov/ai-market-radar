"""Показывает общий отчёт о ценах, ассортименте и отзывах."""

import streamlit as st
from utils.api import ApiError, get_json, post_json
from utils.ui import POSITION_TITLES, REASON_TITLES, RELATION_TITLES, STATUS_TITLES

st.caption(
    "Наблюдения по вашему магазину и выбранным конкурентам. Цифры помогают найти вопросы "
    "для проверки; сами по себе они не доказывают, что цену нужно менять или новый товар "
    "точно будут покупать."
)

api = st.session_state.api_url
try:
    projects = get_json("/api/v1/projects", api)
except ApiError as exc:
    st.error(f"Список проектов недоступен: {exc}")
    st.stop()
if not projects:
    st.info("Проектов пока нет. Создайте его на странице «Мой магазин».")
    st.stop()

names = {f"{item['name']} · {item['id'][:8]}": item["id"] for item in projects}
project_id = names[st.selectbox("Проект", list(names), key="report-project")]
controls = st.columns([1, 3])
with controls[0]:
    history_days = st.number_input(
        "История цен, дней (0 — весь период)", min_value=0, max_value=3650, value=0, step=30
    )
with controls[1]:
    st.caption("Период влияет только на график истории цен; текущие сравнения используют последние данные.")

params: dict[str, object] = {"history_days": int(history_days)} if history_days else {}
try:
    report = get_json(f"/api/v1/projects/{project_id}/reports/current", api, params)
except ApiError as exc:
    st.error(f"Отчёт недоступен: {exc}")
    st.stop()

benchmark = report["benchmark"]
summary = benchmark["summary"]
coverage = benchmark["coverage"]
reviews = report["reviews"]
sample = reviews["sample"]
run = report["run"]
recommendations = (run or {}).get("recommendations", [])
approved_count = sum(item["status"] == "approved" for item in recommendations)

st.subheader("Кратко о данных")
metrics = st.columns(4)
metrics[0].metric("Товары с ценовым сравнением", summary["compared"])
metrics[1].metric(
    "Сравнимые товары нашего каталога",
    f"{coverage['covered']} из {coverage['own_total']} ({coverage['rate']}%)",
)
metrics[2].metric("Отзывы в выборке", sample["reviews_total"])
metrics[3].metric("Рекомендации, принятые вами", approved_count)
st.caption(
    f"Отчёт собран {report['generated_at']}. Для ценового сравнения пропущено товаров: "
    f"{summary['skipped']}. Количество сравнений и процент покрытия показывают полноту данных, "
    "а не готовый совет изменить цену."
)
st.caption(
    "Процент сравнимых товаров — от всех карточек вашего магазина: в числителе позиции с "
    "подтверждённым совпадением и достаточным числом свежих цен конкурентов."
)

st.header("1. Наши цены и цены конкурентов")
st.write(
    "Сравниваем цену вашего товара с медианной ценой сопоставимых товаров конкурентов. "
    "Медиана — середина списка цен. Индекс 100 означает равенство медиане; 110 — ваша цена "
    "примерно на 10% выше. Это ориентир для проверки, а не автоматический совет изменить цену."
)
if not benchmark["price"]:
    st.warning("Пригодных сравнений пока нет. Проверьте совпадения на странице «Сравнение товаров» и обновите цены конкурентов.")
else:
    high = [item for item in benchmark["price"] if item["position"] == "above_median"]
    low = [item for item in benchmark["price"] if item["position"] == "below_median"]
    at = len(benchmark["price"]) - len(high) - len(low)
    cols = st.columns(3)
    cols[0].metric("Выше медианной цены конкурентов", len(high))
    cols[1].metric("Около медианной цены", at)
    cols[2].metric("Ниже медианной цены конкурентов", len(low))
    st.caption(
        "Проверьте сначала товары с большой разницей, затем сопоставьте её с себестоимостью, "
        "маржой, сроком изготовления и спросом. Сопоставимые, но не идентичные товары помечены отдельно."
    )
    st.dataframe(
        [
            {
                "Товар вашего магазина": item["title"],
                "Сходство товаров": RELATION_TITLES.get(item["relation"], item["relation"]),
                "Ваша цена": item["own_price"],
                "Медианная цена конкурентов": item["median_competitor_price"],
                "Индекс (100 = медиана)": item["index"],
                "Цена относительно конкурентов": POSITION_TITLES.get(item["position"], item["position"]),
            }
            for item in benchmark["price"]
        ], hide_index=True, use_container_width=True,
    )
    with st.expander("Посмотреть источники цен"):
        for item in benchmark["price"]:
            st.markdown(f"**{item['title']}** — {item['relation_note']}")
            for offer in [item["own_offer"], *item["competitor_offers"]]:
                role = "Ваш магазин" if offer["source_role"] == "own" else offer["source_title"]
                freshness = "" if offer["fresh"] else " · цена может быть устаревшей"
                st.markdown(f"- {role}: {offer['price']} {offer['currency']}{freshness} · [открыть страницу товара]({offer['source_url']})")

st.header("2. Что есть у конкурентов, но не найдено в нашем каталоге")
st.write(
    "Пробел ассортимента — подкатегория или вариант товара, найденные минимум у двух "
    "конкурентов, но не найденные у вас. Это повод проверить спрос и возможность поставки, "
    "а не доказательство будущих продаж или прибыли."
)
gaps = benchmark["assortment"]["categories"] + benchmark["assortment"]["products"]
if not gaps:
    st.info("По текущим данным заметных пробелов не найдено.")
else:
    st.caption(benchmark["assortment"]["caveat"])
    st.dataframe(
        [
            {
                "Чего нет у нас": item["label"],
                "Вид пробела": "подкатегория" if item["kind"] == "category" else "вариант товара",
                "Конкурентов": item["competitor_count"],
                "Где найдено": ", ".join(item["competitors"]),
                "Цены, от–до": f"{item['min_price']}–{item['max_price']}" if item["min_price"] is not None else "не указаны",
            }
            for item in gaps
        ], hide_index=True, use_container_width=True,
    )

st.header("3. Что покупатели отмечают в отзывах")
period = f"{sample['date_from']} — {sample['date_to']}" if sample.get("date_from") and sample.get("date_to") else "период не указан"
st.info(
    f"Проанализировано отзывов: **{sample['reviews_total']}**. Источники: "
    f"{', '.join(f'{name} ({count})' for name, count in sample['sources'].items()) or 'не указаны'}. "
    f"Период: {period}. {reviews['caveat']}"
)
if sample.get("synthetic"):
    st.warning("Это синтетические демонстрационные отзывы, а не реальные отзывы покупателей. Их распределение не описывает реальный спрос или качество магазина.")

problems_col, strengths_col = st.columns(2)
with problems_col:
    st.markdown("**На что жалуются в выборке**")
    if reviews["problems"]:
        st.dataframe(
            [{"Проблема": item["label"], "Отзывов с проблемой": item["count"], "Доля выборки": f"{item['share']}%"} for item in reviews["problems"]],
            hide_index=True, use_container_width=True,
        )
    else:
        st.caption("Негативных упоминаний не найдено.")
with strengths_col:
    st.markdown("**Что хвалят в выборке**")
    if reviews["strengths"]:
        st.dataframe(
            [{"Положительно отмечают": item["label"], "Отзывов с похвалой": item["count"], "Доля выборки": f"{item['share']}%"} for item in reviews["strengths"]],
            hide_index=True, use_container_width=True,
        )
    else:
        st.caption("Положительных упоминаний не найдено.")
st.caption(
    "Доля — процент собранных отзывов, а не всех покупателей. Один аспект может появиться "
    "и среди жалоб, и среди похвалы: разные люди оценивают его по-разному."
)
quotes = [item for item in reviews["problems"] if item["evidence"]]
if quotes:
    with st.expander("Примеры отзывов, на которых основаны выводы"):
        choices = {f"{item['label']} · {item['count']} отзывов с жалобой": item for item in quotes}
        chosen = st.selectbox("Тема", list(choices), key="report-quotes")
        for index, evidence in enumerate(choices[chosen]["evidence"][:5]):
            st.markdown(f"**{evidence['source_title']} · {evidence['review_date']}**  \n«{evidence['quote']}»")
            st.link_button("Открыть этот отзыв на сайте", evidence["source_url"], key=f"review-link-{index}-{evidence['source_title']}")

st.header("4. Рекомендации для проверки")
st.write(
    "Рекомендации создаются отдельным запуском исследования. Агент изучает выбранный вопрос, "
    "доступные цены и/или отзывы, проверяет гипотезы и прикладывает основания. Здесь показан "
    "последний прогон; чтобы получить новые рекомендации, запустите анализ ещё раз."
)
st.page_link("app_pages/agent.py", label="Запустить новое исследование или повторить анализ", icon=":material/rocket_launch:")
if run is None:
    st.info("Исследований пока нет. Запустите анализ — результат появится здесь.")
else:
    quality = run.get("data_quality") or {}
    st.caption(
        f"Последний анализ: «{run['question']}» · {run['created_at']} · статус: {run['status']} · "
        f"отзывов: {quality.get('reviews_total', 0)} · сравнений товаров: {quality.get('compared', 0)}"
    )
    if not recommendations:
        st.info("В последнем прогоне рекомендаций нет. Откройте «Идеи для магазина», чтобы увидеть причины или запустить новый анализ.")
    for item in recommendations:
        with st.container(border=True):
            st.markdown(f"**{item['title']}** · _{STATUS_TITLES.get(item['status'], item['status'])}_")
            st.write(item["hypothesis"])
            st.caption(f"Тема: {item['business_area']} · уверенность: {item['confidence_level']} · что измерить: {item['expected_metric']} ({item['expected_direction']})")
            if item["why_now"]:
                st.write(f"Почему обратить внимание сейчас: {item['why_now']}")
            for index, evidence in enumerate(item["evidence"]):
                st.markdown(f"- Основание: {evidence['excerpt']}")
                if evidence.get("source_url"):
                    st.link_button("Открыть источник", evidence["source_url"], key=f"rec-source-{item['recommendation_id']}-{index}")
            st.info(f"Ограничения вывода: {item['limitations']}")
            if item["status"] in {"draft", "reviewed"}:
                approve, reject = st.columns(2)
                if approve.button("Принять рекомендацию", key=f"rep-ok-{item['recommendation_id']}"):
                    post_json(f"/api/v1/projects/{project_id}/recommendations/{item['recommendation_id']}/decision", api, {"approved": True})
                    st.rerun()
                if reject.button("Отклонить рекомендацию", key=f"rep-no-{item['recommendation_id']}"):
                    post_json(f"/api/v1/projects/{project_id}/recommendations/{item['recommendation_id']}/decision", api, {"approved": False})
                    st.rerun()

st.header("Почему некоторые товары не сравнились")
if not benchmark["skipped"]:
    st.caption("Все найденные пары, пригодные для сравнения, учтены.")
else:
    counts: dict[str, int] = {}
    for item in benchmark["skipped"]:
        counts[item["reason_code"]] = counts.get(item["reason_code"], 0) + 1
    st.dataframe(
        [{"Почему сравнение невозможно": REASON_TITLES.get(code, code), "Товаров": count} for code, count in sorted(counts.items(), key=lambda pair: -pair[1])],
        hide_index=True, use_container_width=True,
    )
st.caption(
    f"Сравниваются цены не старше {benchmark['settings']['price_ttl_days']} дней; "
    f"минимум предложений конкурентов на товар: {benchmark['settings']['min_competitor_offers']}. "
    f"Последнее обновление цен: {benchmark['generated_at']}."
)
