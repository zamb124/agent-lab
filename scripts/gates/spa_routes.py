"""Парсер реестра маршрутов frontend SPA для гейтов.

Единственный источник правды о навигации — ``FRONTEND_ROUTES`` в
``apps/frontend/ui/app/frontend-routes.ts``; производные наборы
(``LANDING_ROUTE_KEYS``/``PUBLIC_ROUTE_KEYS``) выводятся из цепочек ``parent``
и не хранятся литералами. Гейты зеркалят ту же деривацию на Python — это
осознанная независимая реимплементация проверки, а не дублирование источника.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from scripts.gates.kit import REPO_ROOT

FRONTEND_ROUTES_TS = REPO_ROOT / "apps" / "frontend" / "ui" / "app" / "frontend-routes.ts"

_ROUTES_BLOCK_RE: re.Pattern[str] = re.compile(
    r"FRONTEND_ROUTES[^=]*=\s*\[(.*?)\n\];", re.DOTALL
)
_ROUTE_OBJECT_RE: re.Pattern[str] = re.compile(r"\{\s*key:\s*'([^']+)'([^}]*)\}")
_PATH_FIELD_RE: re.Pattern[str] = re.compile(r"path:\s*'([^']*)'")
_PARENT_FIELD_RE: re.Pattern[str] = re.compile(r"parent:\s*'([^']+)'")


@dataclass(frozen=True)
class SpaRoute:
    """Маршрут SPA-реестра: ключ, путь, родитель и владение document meta."""

    key: str
    path: str
    parent: str | None
    owns_document_meta: bool


def parse_spa_routes() -> dict[str, SpaRoute]:
    """Реестр маршрутов по ключу. Отсутствие блока — падение: реестр обязателен."""
    text = FRONTEND_ROUTES_TS.read_text(encoding="utf-8")
    block = _ROUTES_BLOCK_RE.search(text)
    if block is None:
        raise RuntimeError(f"{FRONTEND_ROUTES_TS}: не найден блок FRONTEND_ROUTES")
    routes: dict[str, SpaRoute] = {}
    for match in _ROUTE_OBJECT_RE.finditer(block.group(1)):
        key = match.group(1)
        body = match.group(2)
        path_match = _PATH_FIELD_RE.search(body)
        parent_match = _PARENT_FIELD_RE.search(body)
        if key in routes:
            raise RuntimeError(f"{FRONTEND_ROUTES_TS}: дубль ключа маршрута {key}")
        routes[key] = SpaRoute(
            key=key,
            path=path_match.group(1) if path_match else "",
            parent=parent_match.group(1) if parent_match else None,
            owns_document_meta="ownsDocumentMeta" in body,
        )
    if not routes:
        raise RuntimeError(f"{FRONTEND_ROUTES_TS}: пустой реестр FRONTEND_ROUTES")
    return routes


def root_ancestor_of(routes: dict[str, SpaRoute], key: str) -> str:
    """Корень цепочки parent — зеркало ``rootAncestorOf`` из frontend-routes.ts."""
    current = key
    seen = {current}
    while True:
        route = routes.get(current)
        if route is None:
            raise RuntimeError(f"frontend-routes: неизвестный ключ маршрута {current}")
        parent = route.parent
        if parent is None:
            return current
        if parent not in routes:
            raise RuntimeError(f"frontend-routes: маршрут {current} ссылается на неизвестный parent {parent}")
        if parent in seen:
            raise RuntimeError(f"frontend-routes: цикл parent на {parent}")
        seen.add(parent)
        current = parent


def landing_route_keys(routes: dict[str, SpaRoute]) -> set[str]:
    """Поддерево корня 'landing' — маркетинговая поверхность.

    Пустое множество — сломанная деривация, а не валидное состояние:
    без маркетинговой поверхности гейты, сверяющие покрытие, прошли бы вакуумно.
    """
    keys = {key for key in routes if root_ancestor_of(routes, key) == "landing"}
    if not keys:
        raise RuntimeError("frontend-routes: пустое поддерево 'landing'")
    return keys


def public_route_keys(routes: dict[str, SpaRoute]) -> set[str]:
    """Всё, что не поддерево 'dashboard', — доступно без сессии.

    Пустое множество — сломанная деривация: сравнения покрытия в гейтах
    выродились бы в вакуумный проход.
    """
    keys = {key for key in routes if root_ancestor_of(routes, key) != "dashboard"}
    if not keys:
        raise RuntimeError("frontend-routes: пустое множество публичных маршрутов")
    return keys
