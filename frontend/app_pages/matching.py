"""Помогает решить, какие товары магазина и конкурентов совпадают."""

import streamlit as st

from utils.api import ApiError, get_json, post_json

RELATIONS = {
    "all": "Все сравнения",
    "exact": "Тот же товар",
    "comparable": "Сопоставимая комплектация",
    "similar": "Похожие товары",
}
STATUSES = {
    "all": "Все решения",
    "suggested": "Ждут вашего решения",
    "confirmed": "Подтверждены",
    "rejected": "Отклонены",
}
RELATION_HELP = {
    "exact": "Система нашла признаки одного и того же товара, например общий штрихкод или артикул.",
    "comparable": "Ключевые характеристики совпали. Комплектации можно сравнить по цене, хотя сами изделия могут отличаться.",
    "similar": "Товары похожи, но важная характеристика отличается или не найдена. Их цены не включаются в сравнение.",
}
MATCH_METHODS = {
    "exact_gtin": "Совпал штрихкод",
    "exact_mpn_brand": "Совпали артикул и бренд",
    "brand_model": "Совпали бренд и модель",
    "attribute_similarity": "Сравнение характеристик",
    "manual": "Ручное сопоставление",
}
CONFIG_LABELS = {
    "product_type": "Тип изделия",
    "format": "Формат",
    "cover_material": "Материал",
    "volume_pages": "Объём",
    "personalization": "Персонализация",
}
CONFIG_VALUES = {
    "photo_album": "Фотоальбом",
    "family_book": "Родовая или персональная книга",
    "coin_album": "Альбом для монет",
    "document_folder": "Папка для документов",
    "photo_frame": "Фоторамка",
    "case_packaging": "Футляр или упаковка",
    "natural_leather": "Натуральная кожа",
    "eco_leather": "Экокожа",
    "none": "Без именной персонализации",
    "name_or_monogram": "Имя или монограмма",
}


def _display_value(key: str, value: object) -> str:
    """Переводит значения конфигурации в подписи для страницы."""
    if key == "volume_pages":
        return f"{value} стр."
    return CONFIG_VALUES.get(str(value), str(value))


def _details(item: dict, side: str) -> dict[str, str]:
    """Возвращает заполненные характеристики карточки на выбранной стороне пары."""
    info = item[f"listing_{side}_comparison"]
    rows = {
        "Бренд": info.get("brand"),
        "Модель": info.get("model"),
        "Артикул": info.get("sku"),
        "Категория": _display_value("category", info["category"])
        if info.get("category")
        else None,
    }
    rows.update(
        {
            CONFIG_LABELS[key]: _display_value(key, value)
            for key, value in info.get("config", {}).items()
            if key in CONFIG_LABELS
        }
    )
    price = info.get("price")
    if price is not None:
        decimals = 0 if float(price).is_integer() else 2
        price_label = f"{price:,.{decimals}f} {info.get('currency') or ''}".replace(",", " ")
        if info.get("price_type") == "from":
            price_label = f"от {price_label}"
        rows["Цена на момент последнего сбора"] = price_label.strip()
    else:
        rows["Цена на момент последнего сбора"] = "Не указана"
    if info.get("production_time_days") is not None:
        rows["Срок изготовления"] = f"{info['production_time_days']} дн."
    return {label: str(value) for label, value in rows.items() if value not in (None, "")}


def _source_title(item: dict, side: str) -> str:
    """Возвращает короткое имя сайта для заголовка карточки."""
    return item[f"listing_{side}_source"]


def _set_filter(key: str, value: str) -> None:
    st.session_state[key] = value
    st.rerun()


st.caption(
    "Сверьте карточки своего магазина с товарами конкурентов. Подтверждённые точные "
    "совпадения и сопоставимые комплектации используются для сравнения цен."
)

api = st.session_state.api_url
try:
    projects = get_json("/api/v1/projects", api)
except ApiError as exc:
    st.error(f"Не удалось загрузить рабочие пространства: {exc}")
    st.stop()

if not projects:
    st.info("Рабочих пространств пока нет. Создайте магазин на странице «Рабочее пространство».")
    st.stop()

project_names = {f"{item['name']} · {item['id'][:8]}": item["id"] for item in projects}
project_label = st.selectbox(
    "Рабочее пространство",
    list(project_names),
    help="Одно пространство включает описание вашего магазина и добавленные сайты конкурентов.",
)
project_id = project_names[project_label]
st.caption(
    "На этой странице всегда сравнивается ваш товар с товаром конкурента. "
    "Пары конкурентов между собой здесь не показываются."
)

with st.expander("Как обновить список сравнений"):
    st.write(
        "Система повторно найдёт возможные совпадения в уже собранных карточках каталога. "
        "Сайты при этом не обходятся — сначала обновите данные на странице «Сайты конкурентов». "
        "Сохранённые решения по неизменившимся карточкам останутся в силе."
    )
if st.button("Обновить список сравнений", icon=":material/sync:"):
    try:
        summary = post_json(f"/api/v1/projects/{project_id}/matches/run", api, {})
        st.success(
            "Список обновлён: "
            f"{summary['exact_groups']} точных групп, "
            f"{summary['comparable_groups']} сопоставимых групп, "
            f"{summary['similar_pairs']} похожих пар; "
            f"{summary['suggested']} ждут решения."
        )
    except ApiError as exc:
        st.error(f"Не удалось обновить список сравнений: {exc}")

try:
    response = get_json(f"/api/v1/projects/{project_id}/matches", api, {"limit": 1000})
except ApiError as exc:
    st.error(f"Не удалось загрузить сравнения: {exc}")
    st.stop()

all_matches = response["items"]
items = [
    item
    for item in all_matches
    if {item["listing_a_role"], item["listing_b_role"]} == {"own", "competitor"}
]
status_key = "match_status_filter"
relation_key = "match_relation_filter"
st.session_state.setdefault(status_key, "all")
st.session_state.setdefault(relation_key, "all")

st.subheader("Что требует внимания")
status_columns = st.columns(4)
status_counts = {
    status: sum(item["status"] == status for item in items)
    for status in ("suggested", "confirmed", "rejected")
}
status_buttons = [("all", "Все сравнения", len(items))] + [
    (key, STATUSES[key], status_counts[key]) for key in ("suggested", "confirmed", "rejected")
]
for column, (key, title, count) in zip(status_columns, status_buttons, strict=True):
    if column.button(
        f"{title} · {count}",
        key=f"status-{key}",
        type="primary" if st.session_state[status_key] == key else "secondary",
        use_container_width=True,
    ):
        _set_filter(status_key, key)

st.caption("Тип сравнения")
relation_columns = st.columns(4)
relation_counts = {
    relation: sum(item["relation"] == relation for item in items)
    for relation in ("exact", "comparable", "similar")
}
relation_buttons = [("all", "Все типы", len(items))] + [
    (key, RELATIONS[key], relation_counts[key])
    for key in ("exact", "comparable", "similar")
]
for column, (key, title, count) in zip(relation_columns, relation_buttons, strict=True):
    if column.button(
        f"{title} · {count}",
        key=f"relation-{key}",
        type="primary" if st.session_state[relation_key] == key else "secondary",
        use_container_width=True,
    ):
        _set_filter(relation_key, key)

filtered = [
    item
    for item in items
    if (st.session_state[status_key] == "all" or item["status"] == st.session_state[status_key])
    and (
        st.session_state[relation_key] == "all"
        or item["relation"] == st.session_state[relation_key]
    )
]
filtered.sort(
    key=lambda item: (
        not (item["listing_a_role"] == "own" or item["listing_b_role"] == "own"),
        item["relation"] == "similar",
        item["status"] != "suggested",
    )
)

with st.expander("Имя для истории решений — необязательно"):
    reviewer = st.text_input(
        "Ваше имя или роль",
        key="match_reviewer",
        placeholder="Например, владелец магазина",
        help="Будет сохранено рядом с решением, чтобы позже было видно, кто его принял.",
    )
reviewer = reviewer.strip() or None

if not filtered:
    if not items and not all_matches:
        st.info(
            "Сравнений пока нет. Сначала соберите каталог на странице «Сайты конкурентов», "
            "затем обновите список сравнений здесь."
        )
    elif not items:
        st.info(
            "Пока нет сравнений вашего магазина с конкурентами. Проверьте, что свой сайт "
            "добавлен как «Свой магазин», а сайты конкурентов подключены и собраны. "
            "Затем обновите список сравнений."
        )
    else:
        st.info("По выбранным фильтрам сравнений нет. Нажмите «Все сравнения», чтобы увидеть список.")
    st.stop()

st.subheader(f"Сравнения · {len(filtered)}")
for index, item in enumerate(filtered):
    relation = item["relation"]
    status = item["status"]
    status_title = {
        "suggested": "Нужно ваше решение",
        "confirmed": "Подтверждено",
        "rejected": "Отклонено",
    }[status]
    relation_title = RELATIONS[relation]
    heading = (
        f"{relation_title} · {status_title} · "
        f"{item['listing_a_title']} ↔ {item['listing_b_title']}"
    )
    with st.expander(heading, expanded=index == 0):
        if relation in RELATION_HELP:
            st.info(RELATION_HELP[relation])

        own_side = "a" if item["listing_a_role"] == "own" else "b"
        competitor_side = "b" if own_side == "a" else "a"
        side_details = {
            "own": _details(item, own_side),
            "competitor": _details(item, competitor_side),
        }
        compared_fields = [
            label
            for label in ("Бренд", "Модель", "Артикул", "Категория", *CONFIG_LABELS.values())
            if label in side_details["own"] or label in side_details["competitor"]
        ]
        differences = {
            label
            for label in compared_fields
            if side_details["own"].get(label) != side_details["competitor"].get(label)
        }
        st.caption("Жёлтая подсветка показывает характеристику, которая отличается или не указана.")
        left, right = st.columns(2)
        sides = (
            (left, own_side, "own", "Ваш товар"),
            (right, competitor_side, "competitor", "Товар конкурента"),
        )
        for column, side, card_key, card_title in sides:
            with column:
                st.markdown(f"#### {card_title} · {_source_title(item, side)}")
                st.markdown(f"**{item[f'listing_{side}_title']}**")
                details = side_details[card_key]
                for label in compared_fields:
                    value = details.get(label, "Не указано")
                    if label in differences:
                        st.warning(f"**{label}**\n\n{value}", icon=":material/compare:")
                    else:
                        st.markdown(f"**{label}:** {value}")
                context_fields = ("Цена на момент последнего сбора", "Срок изготовления")
                for label in context_fields:
                    if label in details:
                        st.markdown(f"**{label}:** {details[label]}")
                if not compared_fields:
                    st.caption("Характеристики карточки не извлечены.")

        if differences:
            st.warning(f"Различаются характеристики: {', '.join(sorted(differences))}.")
        elif compared_fields:
            st.success("Все найденные ключевые характеристики совпадают.")
        else:
            st.warning("Система не нашла характеристик для наглядного сравнения.")

        with st.expander("Как система нашла эту пару"):
            st.write(MATCH_METHODS.get(item["match_type"], "Автоматическое сопоставление карточек."))

        if relation in {"exact", "comparable"}:
            st.caption(
                "После подтверждения эта пара может участвовать в сравнении цен. "
                "Цены сравниваются только при наличии подходящих и актуальных данных."
            )
        else:
            st.caption("Эта пара остаётся справочной: её цены не включаются в сравнение.")

        if status == "suggested":
            if relation == "similar":
                st.markdown(
                    "Подтверждение сохранит карточки в группе похожих товаров. "
                    "Их цены всё равно не будут сравниваться. Если связь лишняя, отклоните пару."
                )
                confirm_label = "Подтвердить сходство"
            else:
                st.markdown(
                    "Подтверждение объединит карточки как один товар. Если это разные товары, "
                    "отклоните пару — система сохранит ваше решение."
                )
                confirm_label = "Подтвердить совпадение"
            actions = st.columns(2)
            if actions[0].button(
                confirm_label,
                key=f"yes-{item['match_id']}",
                icon=":material/check:",
                type="primary",
                use_container_width=True,
            ):
                try:
                    post_json(
                        f"/api/v1/projects/{project_id}/matches/{item['match_id']}/decision",
                        api,
                        {"status": "confirmed", "reviewed_by": reviewer},
                    )
                    st.rerun()
                except ApiError as exc:
                    st.error(f"Не удалось сохранить подтверждение: {exc}")
            if actions[1].button(
                "Это разные товары",
                key=f"no-{item['match_id']}",
                icon=":material/close:",
                use_container_width=True,
            ):
                try:
                    post_json(
                        f"/api/v1/projects/{project_id}/matches/{item['match_id']}/decision",
                        api,
                        {"status": "rejected", "reviewed_by": reviewer},
                    )
                    st.rerun()
                except ApiError as exc:
                    st.error(f"Не удалось сохранить решение: {exc}")
        else:
            st.caption("Решение сохранено. При изменении данных пары система проверит её заново.")
