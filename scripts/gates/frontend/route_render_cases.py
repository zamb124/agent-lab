"""Каждый роут реестра обязан иметь case в renderRoute, а публичный —
в _renderPublic одновременно.

Источник правды о маршрутах — ``FRONTEND_ROUTES`` в ``frontend-routes.ts``;
``PUBLIC_ROUTE_KEYS`` деривируется из цепочек parent (зеркало —
``scripts/gates/spa_routes.py``), литеральных списков в коде нет.

Пойманные инциденты одного класса:
- products/linnex-agent — в таблице маршрутов, но без case: роутер молча падал
  в default и рендерил лендинг (первая версия гейта смотрела только products|blog|demo).
- desktop-auth — без case и без публичной классификации: страница подтверждения входа
  десктопа проваливалась в дашборд, авторизация приложения не работала.
Падение молчаливое: ни tsc, ни runtime не сигнализируют — только гейт.
"""
import re
import sys

from scripts.gates.kit import REPO_ROOT
from scripts.gates.spa_routes import parse_spa_routes, public_route_keys

APP = REPO_ROOT / "apps/frontend/ui/app/frontend-app.ts"

_KEY_RE = re.compile(r"'([a-z0-9_-]+)'")


def main() -> int:
    src = APP.read_text()
    errors: list[str] = []

    routes = parse_spa_routes()
    route_keys = set(routes)
    cases = set(re.findall(r"case '([a-z0-9_-]+)':", src))

    missing_case = sorted(route_keys - cases)
    if missing_case:
        errors.append(f"роуты без case в renderRoute: {missing_case}")

    public_keys = public_route_keys(routes)

    start = src.find("\n    _renderPublic(routeKey")
    end = src.find("\n    _renderConsole(routeKey", start)
    region = src[start:end] if start != -1 and end != -1 else ""
    public_cases = set(re.findall(r"case '([a-z0-9_-]+)':", region))

    not_in_public_set = sorted(public_cases - public_keys)
    if not_in_public_set:
        errors.append(f"case есть в _renderPublic, но маршрут не публичный: {not_in_public_set}")
    no_public_case = sorted(public_keys - public_cases)
    if no_public_case:
        errors.append(f"публичный маршрут без case в _renderPublic: {no_public_case}")

    if errors:
        for error in errors:
            print(f"route_render_cases: {error}")
        return 1
    print(f"route_render_cases: OK ({len(route_keys)} роутов, {len(public_keys)} публичных)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
