#!/usr/bin/env bash
# Одинаковый охват для исходников JS и TS. Код 1 у rg означает чистый результат.
set -eu
check() {
    local pattern="$1"
    shift
    # An explicit include glob also selects ignored bundles containing third-party code.
    if rg -nUP -g '*.{js,jsx,mjs,cjs,ts,tsx,mts,cts,html}' -g '!**/vendor/**' \
        -g '!core/frontend/embed-dist/**' "$pattern" "$@" >&2; then
        exit 1
    else
        local status=$?
        if [ "$status" -ne 1 ]; then exit "$status"; fi
    fi
}

roots=(apps core sdk desktop mobile scripts)
check "\bDate\s*(?:\??\.\s*parse\b|\[\s*['\"]parse['\"]\s*\])" "${roots[@]}"
check "\.\s*toISOString\b|\[\s*['\"]toISOString['\"]\s*\]" -g '!core/frontend/static/lib/utils/utc-clock.ts' "${roots[@]}"
check '\bnew\s+Date\s*\(\s*(?![\s)])|\.\s*toLocale(?:Date|Time)String\s*\(' apps/*/ui
# ISO-строка с дробью сортируется раньше целой секунды с Z. Сравниваются моменты.
check '\b\w+_at\s*\)?\s*\.\s*localeCompare\b|\.\s*localeCompare\s*\([^()\n]*\.\w+_at\b' "${roots[@]}"
