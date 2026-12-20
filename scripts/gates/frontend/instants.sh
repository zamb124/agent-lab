#!/usr/bin/env bash
# Одинаковый охват для исходников JS и TS. Код 1 у rg означает чистый результат.
set -eu
check() {
    local pattern="$1"
    shift
    if rg -nUP -g '*.{js,jsx,mjs,cjs,ts,tsx,mts,cts,html}' -g '!**/vendor/**' "$pattern" "$@" >&2; then
        exit 1
    else
        local status=$?
        if [ "$status" -ne 1 ]; then exit "$status"; fi
    fi
}

check "\bDate\s*(?:\??\.\s*parse\b|\[\s*['\"]parse['\"]\s*\])|\.\s*toISOString\b|\[\s*['\"]toISOString['\"]\s*\]" apps core/frontend
check '\bnew\s+Date\s*\(\s*(?![\s)])|\.\s*toLocale(?:Date|Time)String\s*\(' apps/*/ui
# ISO-строка с дробью сортируется раньше целой секунды с Z. Сравниваются моменты.
check '\b\w+_at\s*\)?\s*\.\s*localeCompare\b|\.\s*localeCompare\s*\([^()\n]*\.\w+_at\b' apps core/frontend
