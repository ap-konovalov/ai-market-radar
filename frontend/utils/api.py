"""Отправляет запросы с интерфейса на сервер и показывает понятные ошибки."""

import os

import httpx
import streamlit as st

DEFAULT_API_URL = os.getenv("API_URL", "http://127.0.0.1:8000")


class ApiError(RuntimeError):
    """Сообщает, что запрос к серверу завершился ошибкой."""


@st.cache_resource
def get_client(base_url: str) -> httpx.Client:
    """Один клиент на адрес: соединения переиспользуются между запросами."""
    return httpx.Client(base_url=base_url, timeout=5.0)


def get_json(path: str, base_url: str, params: dict | None = None) -> dict:
    """Запрашивает данные у сервера и сообщает о понятной причине ошибки."""
    try:
        response = get_client(base_url).get(path, params=params)
        response.raise_for_status()
    except httpx.TimeoutException as exc:
        raise ApiError("API не ответил за 5 секунд. Проверьте, запущен ли API.") from exc
    except httpx.ConnectError as exc:
        raise ApiError("Не удалось подключиться к API. Проверьте, запущен ли API.") from exc
    except httpx.HTTPStatusError as exc:
        raise ApiError(_response_error(exc.response)) from exc
    except httpx.HTTPError as exc:
        raise ApiError(f"Ошибка запроса к API: {exc!s}".strip()) from exc

    return response.json()


def post_json(path: str, base_url: str, payload: dict, timeout: float = 180.0) -> dict:
    """Отправляет данные на сервер и ждёт ответ, даже если анализ занимает время."""
    try:
        response = get_client(base_url).post(path, json=payload, timeout=timeout)
        response.raise_for_status()
    except httpx.TimeoutException as exc:
        raise ApiError(
            f"API не ответил за {timeout:g} секунд. Прогон мог завершиться на сервере; "
            "обновите страницу и проверьте историю запусков перед повтором."
        ) from exc
    except httpx.ConnectError as exc:
        raise ApiError("Не удалось подключиться к API. Проверьте, запущен ли API.") from exc
    except httpx.HTTPStatusError as exc:
        raise ApiError(_response_error(exc.response)) from exc
    except httpx.HTTPError as exc:
        raise ApiError(f"Ошибка запроса к API: {exc!s}".strip()) from exc

    return response.json()


def _response_error(response: httpx.Response) -> str:
    """Преобразует ошибку сервера в понятное сообщение."""
    try:
        detail = response.json().get("detail")
    except (ValueError, AttributeError):
        detail = None
    if isinstance(detail, list):
        detail = "; ".join(
            str(item.get("msg", item)) if isinstance(item, dict) else str(item)
            for item in detail
        )
    if not detail:
        detail = response.text.strip()[:300] or "сервер не вернул описание ошибки"
    return f"API вернул ошибку {response.status_code}: {detail}"


