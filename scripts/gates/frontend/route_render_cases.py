"""Каждый роут frontend-app.ts обязан иметь case в renderRoute, а публичный —
в _renderPublic и в PUBLIC_ROUTE_KEYS одновременно.

Пойманные инциденты одного класса:
- products/linnex-agent — в таблице маршрутов, но без case: роутер молча падал
  в default и рендерил лендинг (первая версия гейта смотрела только products|blog|demo).
- desktop-auth — без case и без PUBLIC_ROUTE_KEYS: страница подтверждения входа
  десктопа проваливалась в дашборд, авторизация приложения не работала.
Падение молчаливое: ни tsc, ни runtime не сигнализируют — только гейт.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
APP = ROOT / "apps/frontend/ui/app/frontend-app.ts"


def main() -> int:
    src = APP.read_text()
    errors = []

    routes_match = re.search(r"FRONTEND_ROUTES = \[(.*?)\n\];", src, re.S)
    route_keys = (
        set(re.findall(r"\{ key: '([a-z0-9-]+)',", routes_match.group(1)))
        if routes_match
        else set()
    )
    cases = set(re.findall(r"case '([a-z0-9-]+)':", src))

    missing_case = sorted(route_keys - cases)
    if missing_case:
        errors.append(f"роуты без case в renderRoute: {missing_case}")

    public_match = re.search(r"PUBLIC_ROUTE_KEYS = new Set\(\[(.*?)\]\)", src, re.S)
    public_keys = set(re.findall(r"'([a-z0-9-]+)'", public_match.group(1))) if public_match else set()

    start = src.find("\n    _renderPublic(routeKey")
    end = src.find("\n    _renderConsole(routeKey", start)
    region = src[start:end] if start != -1 and end != -1 else ""
    public_cases = set(re.findall(r"case '([a-z0-9-]+)':", region))

    not_in_public_set = sorted(public_cases - public_keys)
    if not_in_public_set:
        errors.append(f"case есть в _renderPublic, но ключа нет в PUBLIC_ROUTE_KEYS: {not_in_public_set}")
    no_public_case = sorted(public_keys - public_cases)
    if no_public_case:
        errors.append(f"ключ в PUBLIC_ROUTE_KEYS, но нет case в _renderPublic: {no_public_case}")

    if errors:
        for error in errors:
            print(f"route_render_cases: {error}")
        return 1
    print(f"route_render_cases: OK ({len(route_keys)} роутов, {len(public_keys)} публичных)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
