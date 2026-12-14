#!/usr/bin/env bash
# Возвращает настройки языковой модели в файле .env к Yandex AI Studio и ищет следы временного провайдера.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
ENV_FILE="$ROOT/.env"
YANDEX_URL="https://llm.api.cloud.yandex.net/v1"
YANDEX_MODEL="yandexgpt-lite"

if [[ ! -f "$ENV_FILE" ]]; then
    echo "нет файла $ENV_FILE: скопируй .env.example в .env"
    exit 1
fi

old_base="$(grep -m1 '^LLM_BASE_URL=' "$ENV_FILE" | cut -d= -f2- || true)"
old_model="$(grep -m1 '^LLM_MODEL=' "$ENV_FILE" | cut -d= -f2- || true)"
old_key="$(grep -m1 '^LLM_API_KEY=' "$ENV_FILE" | cut -d= -f2- || true)"

backup="$ENV_FILE.bak-$(date +%Y%m%d-%H%M%S)"
cp "$ENV_FILE" "$backup"
chmod 600 "$backup"
echo "резервная копия: ${backup#"$ROOT"/} — в ней секреты, в git не коммитить"

tmp="$(mktemp)"
trap 'rm -f "$tmp"' EXIT

awk -v url="$YANDEX_URL" -v model="$YANDEX_MODEL" '
BEGIN {
    n = split("LLM_API_KEY LLM_BASE_URL LLM_MODEL LLM_VERIFY_SSL LLM_CA_BUNDLE LLM_EXTRA_BODY", keys, " ")
    value["LLM_API_KEY"] = ""
    value["LLM_BASE_URL"] = url
    value["LLM_MODEL"] = model
    value["LLM_VERIFY_SSL"] = "true"
    value["LLM_CA_BUNDLE"] = ""
    value["LLM_EXTRA_BODY"] = "{}"
}
{
    lines[NR] = $0
    key = $0
    sub(/=.*/, "", key)
    if (key in value && !first_llm) first_llm = NR
}
END {
    for (i = 1; i <= NR; i++) {
        key = lines[i]
        sub(/=.*/, "", key)
        if (key in value) {
            if (i == first_llm) {
                for (j = 1; j <= n; j++) print keys[j] "=" value[keys[j]]
            }
            continue
        }
        print lines[i]
    }
    if (!first_llm) {
        for (j = 1; j <= n; j++) print keys[j] "=" value[keys[j]]
    }
}
' "$ENV_FILE" > "$tmp"

cat "$tmp" > "$ENV_FILE"

leaks=0

scan() {
    local label="$1" needle="$2"
    [[ -z "$needle" ]] && return 0
    [[ "$needle" == "$YANDEX_URL" || "$needle" == "$YANDEX_MODEL" ]] && return 0
    local hits
    hits="$(grep -rIl --exclude-dir=.venv --exclude-dir=.git --exclude-dir=.idea \
        --exclude-dir=node_modules --exclude-dir=.ruff_cache --exclude-dir=.pytest_cache \
        --exclude='.env' --exclude='.env.bak*' -F "$needle" "$ROOT" 2>/dev/null || true)"
    if [[ -n "$hits" ]]; then
        echo "ВНИМАНИЕ: $label встречается вне .env:"
        printf '%s\n' "$hits" | sed "s|$ROOT/|  - |"
        leaks=1
    fi
}

scan "адрес провайдера" "$old_base"
scan "имя модели" "$old_model"
scan "ключ" "$old_key"

if git -C "$ROOT" rev-parse --git-dir >/dev/null 2>&1; then
    if git -C "$ROOT" ls-files --error-unmatch .env >/dev/null 2>&1; then
        echo "ВНИМАНИЕ: .env попал под контроль git — убери из индекса: git rm --cached .env"
        leaks=1
    fi
    if ! grep -qxF '.env.bak-*' "$ROOT/.gitignore" 2>/dev/null; then
        echo "ВНИМАНИЕ: добавь в .gitignore строку .env.bak-* — в копиях секреты"
        leaks=1
    fi
fi

echo "--- LLM в .env ---"
grep -E '^LLM_(BASE_URL|MODEL|VERIFY_SSL|CA_BUNDLE|EXTRA_BODY)=' "$ENV_FILE"
if grep -q '^LLM_API_KEY=.\+' "$ENV_FILE"; then
    echo "LLM_API_KEY: задан (значение не показываю)"
else
    echo "LLM_API_KEY: пусто — граф пойдёт по правилу (D-018)"
fi

if [[ "$leaks" -ne 0 ]]; then
    echo "Итог: найдены следы временного провайдера. Ключ, который лежал в .env, стоит ротировать."
    exit 1
fi

echo "Итог: LLM-настройки приведены к Yandex AI Studio, следов временного провайдера нет."
