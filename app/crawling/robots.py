"""Читает правила сайта о том, какие страницы разрешено собирать."""

import re
from dataclasses import dataclass, field
from urllib.parse import unquote, urlsplit

from app.crawling.dns import Resolver, system_resolver
from app.crawling.fetcher import FetchError, FetchLimits, fetch_page
from app.crawling.policies import PolicyViolation

USER_AGENT_TOKEN = "ai-market-radar"

_RULE = re.compile(r"^(allow|disallow)\s*:\s*(.*)$", re.IGNORECASE)
_SITEMAP = re.compile(r"^sitemap\s*:\s*(\S+)$", re.IGNORECASE)


@dataclass(frozen=True)
class _Group:
    """Одна группа правил: агенты, которым она адресована, и сами правила."""

    agents: tuple[str, ...]
    rules: tuple[tuple[bool, str], ...]


@dataclass(frozen=True)
class RobotsPolicy:
    """Итог разбора: можно ли идти по пути и какие sitemap сайт объявил."""

    fetched: bool
    body: str = ""
    sitemaps: tuple[str, ...] = ()
    groups: tuple[_Group, ...] = field(default=(), repr=False)

    def allows(self, path: str, *, user_agent: str = USER_AGENT_TOKEN) -> bool:
        """Проверяет, разрешает ли сайт собирать эту страницу."""
        candidate = unquote(urlsplit(path).path or "/")
        best_len = -1
        decision = True
        for allowed, pattern in self._rules_for(user_agent):
            if not self._matches(pattern, candidate):
                continue
            length = len(pattern)
            if length > best_len or (length == best_len and allowed):
                best_len = length
                decision = allowed
        return decision

    def _rules_for(self, user_agent: str) -> tuple[tuple[bool, str], ...]:
        """Выбирает правила сайта, относящиеся к нашему сборщику."""
        name = user_agent.strip().lower()
        exact = [group for group in self.groups if name in group.agents]
        if exact:
            return tuple(rule for group in exact for rule in group.rules)
        prefixed = [
            group for group in self.groups if any(a and name.startswith(a) for a in group.agents)
        ]
        if prefixed:
            return tuple(rule for group in prefixed for rule in group.rules)
        return tuple(rule for group in self.groups if "*" in group.agents for rule in group.rules)

    @staticmethod
    def _matches(pattern: str, path: str) -> bool:
        """Проверяет, подходит ли адрес страницы под правило сайта."""
        if pattern == "":
            return False
        anchored = pattern.endswith("$")
        body = pattern[:-1] if anchored else pattern
        regex = ".*".join(re.escape(part) for part in body.split("*"))
        return re.match(regex + ("$" if anchored else ""), path) is not None


def parse_robots(text: str) -> RobotsPolicy:
    """Разбирает содержимое robots.txt; неизвестные директивы молча пропускаются."""
    groups: list[_Group] = []
    sitemaps: list[str] = []
    current_agents: list[str] = []
    current_rules: list[tuple[bool, str]] = []
    seen_rule = False

    def flush() -> None:
        if current_agents:
            groups.append(_Group(tuple(current_agents), tuple(current_rules)))

    for raw_line in text.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue

        sitemap_match = _SITEMAP.match(line)
        if sitemap_match:
            sitemaps.append(sitemap_match.group(1))
            continue

        key, _, value = line.partition(":")
        if key.strip().lower() == "user-agent":
            
            if seen_rule:
                flush()
                current_agents, current_rules, seen_rule = [], [], False
            current_agents.append(value.strip().lower())
            continue

        rule_match = _RULE.match(line)
        if rule_match and current_agents:
            seen_rule = True
            current_rules.append(
                (rule_match.group(1).lower() == "allow", rule_match.group(2).strip())
            )

    flush()
    return RobotsPolicy(
        fetched=True,
        body=text,
        sitemaps=tuple(dict.fromkeys(sitemaps)),
        groups=tuple(groups),
    )


def load_robots(
    base_url: str,
    *,
    demo_hosts: frozenset[str],
    strict: bool,
    limits: FetchLimits | None = None,
    resolver: Resolver = system_resolver,
) -> RobotsPolicy:
    """Читает robots.txt с корня сайта.

    Нет файла — всё разрешено; 401/403 — сайт закрыт целиком (RFC 9309); 5xx — «неизвестно».
    """
    url = f"{base_url.rstrip('/')}/robots.txt"
    try:
        page = fetch_page(
            url, demo_hosts=demo_hosts, strict=strict, limits=limits, resolver=resolver
        )
    except (FetchError, PolicyViolation):
        return RobotsPolicy(fetched=False)
    if page.status_code in {401, 403}:
        return parse_robots("User-agent: *\nDisallow: /")
    if page.status_code >= 500:
        return RobotsPolicy(fetched=False)
    if page.status_code != 200:
        return parse_robots("")
    return parse_robots(page.text)
