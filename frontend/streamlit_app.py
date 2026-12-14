"""Создаёт меню и запускает страницы приложения."""

import streamlit as st
from utils.api import DEFAULT_API_URL

st.set_page_config(
    page_title="AI Market Radar",
    page_icon=":material/radar:",
    layout="wide",
)

if "api_url" not in st.session_state:
    st.session_state.api_url = DEFAULT_API_URL

page = st.navigation(
    [
        st.Page(
            "app_pages/workspace.py",
            title="Мой магазин",
            icon=":material/storefront:",
            help="Создайте проект и укажите сайт своего магазина.",
        ),
        st.Page(
            "app_pages/competitors.py",
            title="Сайты конкурентов",
            url_path="competitors",
            icon=":material/travel_explore:",
            help="Добавьте сайты и запустите сбор товаров и цен.",
        ),
        st.Page(
            "app_pages/catalog.py",
            title="Собранные товары",
            url_path="catalog",
            icon=":material/inventory_2:",
            help=(
                "Проверьте товары, цены и наличие, найденные на сайте вашего магазина "
                "и сайтах конкурентов."
            ),
        ),
        st.Page(
            "app_pages/matching.py",
            title="Сравнение товаров",
            url_path="matching",
            icon=":material/join_inner:",
            help="Сверьте карточки своего магазина и конкурентов, подтвердите совпадения.",
        ),
        st.Page(
            "app_pages/overview.py",
            title="Сравнение с рынком",
            url_path="overview",
            icon=":material/leaderboard:",
            help="Сравните цены и ассортимент своего магазина с конкурентами.",
        ),
        st.Page(
            "app_pages/agent.py",
            title="Идеи для магазина",
            url_path="agent",
            icon=":material/lightbulb:",
            help="Посмотрите, что можно проверить по ценам и отзывам покупателей.",
        ),
        st.Page(
            "app_pages/report.py",
            title="Сводный отчёт",
            url_path="report",
            icon=":material/description:",
            help="Посмотрите все основные результаты исследования на одной странице.",
        ),
    ],
    position="sidebar",
)

st.title(page.title, icon=page.icon)
page.run()
