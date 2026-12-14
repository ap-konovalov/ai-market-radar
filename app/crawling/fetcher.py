"""Безопасно загружает страницу и проверяет каждый переход на другой адрес."""

import hashlib
import time
from dataclasses import dataclass, field

import httpx

from app.core.logging import get_logger
from app.crawling.dns import Resolver, system_resolver
from app.crawling.policies import PolicyViolation
from app.crawling.url_safety import SafeTarget, ensure_safe

REDIRECT_CODES = frozenset({301, 302, 303, 307, 308})

RETRY_STATUSES = frozenset({502, 503, 504})
log = get_logger("crawling.fetcher")


class FetchError(RuntimeError):
    """Страницу получить не удалось; причина — в тексте сообщения."""


@dataclass(frozen=True)
class FetchLimits:
    """Ограничения одного запроса. Значения приходят из настроек, здесь только форма."""

    timeout_seconds: float = 10.0
    max_bytes: int = 2_000_000
    max_redirects: int = 3
    user_agent: str = "AI-Market-RadarBot/0.1"
    
    retries: int = 2
    backoff_seconds: float = 0.5


@dataclass(frozen=True)
class FetchedPage:
    """Результат загрузки: итоговый адрес, код, тип содержимого и отпечаток тела."""

    url: str
    status_code: int
    content_type: str | None
    content_hash: str
    text: str
    content: bytes = b""
    redirects: list[str] = field(default_factory=list)


def _fetch_once(
    client: httpx.Client,
    target: SafeTarget,
    url: str,
    limits: FetchLimits,
) -> httpx.Response:
    """Один запрос без редиректов: соединение на проверенный IP, имя — в Host и TLS."""
    return client.get(
        target.pinned_url(url),
        headers={
            "Host": target.authority,
            "User-Agent": limits.user_agent,
            "Accept-Encoding": "gzip, deflate",
        },
        extensions={"sni_hostname": target.host},
        follow_redirects=False,
    )


def _read_body(response: httpx.Response, limits: FetchLimits) -> bytes:
    """Читает тело потоком и обрывает загрузку, как только превышен лимит байтов."""
    chunks: list[bytes] = []
    total = 0
    for chunk in response.iter_bytes():
        total += len(chunk)
        if total > limits.max_bytes:
            raise FetchError(
                f"ответ больше {limits.max_bytes} байт — загрузка остановлена"
            )
        chunks.append(chunk)
    return b"".join(chunks)


def _decode(body: bytes, response: httpx.Response) -> str:
    """Текст в кодировке из заголовка; при неизвестной кодировке — UTF-8 с заменой символов."""
    encoding = response.charset_encoding or "utf-8"
    try:
        return body.decode(encoding, errors="replace")
    except LookupError:
        return body.decode("utf-8", errors="replace")


def _client(limits: FetchLimits) -> httpx.Client:
    """Создаёт клиент для загрузки страниц без использования системных прокси."""
    return httpx.Client(timeout=limits.timeout_seconds, trust_env=False)


def _fetch_with_retry(
    client: httpx.Client,
    target: SafeTarget,
    url: str,
    limits: FetchLimits,
) -> httpx.Response:
    """Повторяет запрос только на сетевой сбой и временную ошибку сервера.

    Пауза растёт линейно (backoff * номер попытки). Ответ 4xx не повторяется: это не сбой,
    а решение сервера, и лишние запросы к чужому сайту — нарушение его правил.
    """
    attempts = limits.retries + 1
    for attempt in range(1, attempts + 1):
        try:
            response = _fetch_once(client, target, url, limits)
        except httpx.HTTPError as exc:
            log.warning(
                "fetch failed",
                extra={"url": url, "attempt": attempt, "error": type(exc).__name__},
            )
            if attempt >= attempts:
                raise
            time.sleep(limits.backoff_seconds * attempt)
            continue
        if response.status_code in RETRY_STATUSES and attempt < attempts:
            log.warning(
                "fetch retry on status",
                extra={"url": url, "attempt": attempt, "status": response.status_code},
            )
            time.sleep(limits.backoff_seconds * attempt)
            continue
        return response
    raise FetchError(f"{url}: не удалось получить ответ за {attempts} попыток")  # pragma: no cover


def fetch_page(
    url: str,
    *,
    demo_hosts: frozenset[str],
    strict: bool,
    limits: FetchLimits | None = None,
    resolver: Resolver = system_resolver,
) -> FetchedPage:
    """Скачивает страницу. Каждый шаг редиректа проходит полную проверку заново."""
    limits = limits or FetchLimits()
    redirects: list[str] = []
    current = url

    with _client(limits) as client:
        for _ in range(limits.max_redirects + 1):
            target = ensure_safe(
                current, demo_hosts=demo_hosts, strict=strict, resolver=resolver
            )
            try:
                response = _fetch_with_retry(client, target, current, limits)
            except httpx.HTTPError as exc:
                raise FetchError(f"{current}: сеть недоступна ({exc})") from exc

            if response.status_code in REDIRECT_CODES:
                location = response.headers.get("location")
                if not location:
                    raise FetchError(f"{current}: редирект {response.status_code} без Location")
                redirects.append(current)
                current = str(httpx.URL(current).join(location))
                continue

            body = _read_body(response, limits)
            return FetchedPage(
                url=current,
                status_code=response.status_code,
                content_type=response.headers.get("content-type"),
                content_hash=hashlib.sha256(body).hexdigest(),
                text=_decode(body, response),
                content=body,
                redirects=redirects,
            )

    raise FetchError(
        f"слишком много редиректов (лимит {limits.max_redirects}): {url}"
    )


__all__ = ["FetchError", "FetchLimits", "FetchedPage", "PolicyViolation", "fetch_page"]
