"""Ограничивает обход сайта выбранной частью и задаёт паузы между запросами."""

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import urlsplit


def _path_of(url: str) -> str:
    """Приводит путь из адреса к виду без конечного слэша."""
    return (urlsplit(url).path or "/").rstrip("/") or "/"


def in_scope(url: str, scope: str) -> bool:
    """Проверяет, входит ли адрес в разрешённую часть сайта."""
    if not scope:
        return True
    path = _path_of(url)
    scope = scope.rstrip("/") or "/"
    if path == scope:
        return True
    return path.startswith(f"{scope}/")


def scope_of(base_url: str, path_scope: str) -> str:
    """Возвращает начало разрешённой части сайта."""
    base_path = _path_of(base_url)
    extra = path_scope.strip().rstrip("/")
    if not extra:
        return "" if base_path == "/" else base_path
    if not extra.startswith("/"):
        extra = f"/{extra}"
    return f"{base_path.rstrip('/')}{extra}" or "/"


@dataclass
class RateLimiter:
    """Пауза между запросами к одному домену."""

    delay_seconds: float = 0.0
    _last_call: float | None = field(default=None, repr=False)
    _sleep: Callable[[float], None] = field(default=time.sleep, repr=False)
    
    _now: Callable[[], float] = field(default=time.monotonic, repr=False)

    def wait(self) -> None:
        """Ждёт, если с предыдущего запроса к сайту прошло мало времени."""
        if self.delay_seconds <= 0:
            return
        now = self._now()
        if self._last_call is not None:
            remaining = self.delay_seconds - (now - self._last_call)
            if remaining > 0:
                self._sleep(remaining)
                now = self._now()
        self._last_call = now
