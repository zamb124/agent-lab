"""Каждый публичный роут frontend-app.ts обязан иметь case в renderRoute.

Пойманный инцидент: роут products/linnex-agent был в таблице маршрутов, но без
case в switch renderRoute — роутер молча падал в default и рендерил лендинг.
Падение молчаливое: ни tsc, ни runtime не сигнализируют.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
APP = ROOT / "apps/frontend/ui/app/frontend-app.ts"


def main() -> int:
    src = APP.read_text()
    route_keys = set(
        re.findall(r"\{ key: '([a-z0-9-]+)',\s+path: '(?:products|blog|demo)/", src)
    )
    cases = set(re.findall(r"case '([a-z0-9-]+)':", src))
    missing = sorted(route_keys - cases)
    if missing:
        print(f"route_render_cases: роуты без case в renderRoute: {missing}")
        return 1
    print(f"route_render_cases: OK ({len(route_keys)} роутов покрыто)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
