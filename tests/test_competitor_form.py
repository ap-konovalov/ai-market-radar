"""Проверяет отправку формы подключения конкурента в Streamlit."""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]


def test_competitor_form_requires_confirmation(monkeypatch: pytest.MonkeyPatch) -> None:
    """Кнопка доступна, а запрос отправляется после обеих отметок."""
    monkeypatch.syspath_prepend(str(ROOT / "frontend"))
    from utils import api

    def get_data(path: str, base_url: str) -> list | dict:
        if path == "/api/v1/projects":
            return [{"id": "project-123", "name": "Магазин"}]
        return {} if path.endswith("business-profile") else []

    requests: list[dict] = []

    def post_data(path: str, base_url: str, payload: dict) -> dict:
        requests.append(payload)
        return {}

    monkeypatch.setattr(api, "get_json", get_data)
    monkeypatch.setattr(api, "post_json", post_data)
    page = AppTest.from_file(str(ROOT / "frontend/app_pages/competitors.py"))
    page.session_state["api_url"] = "http://test"
    page.run()
    assert not page.exception
    assert not page.button[0].disabled

    page.text_input[0].set_value("Кожа")
    page.text_input[1].set_value("https://example.ru")
    page.button[0].click().run()
    assert page.warning
    assert not requests

    page.checkbox[0].check()
    page.checkbox[1].check()
    page.button[0].click().run()
    assert not page.exception
    assert len(requests) == 1
    assert requests[0]["display_name"] == "Кожа"
    assert requests[0]["base_url"] == "https://example.ru"
    assert page.success
