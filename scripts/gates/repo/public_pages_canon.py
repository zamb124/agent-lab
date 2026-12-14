#!/usr/bin/env python3
"""CI gate: паритет публичных индексируемых страниц.

Инварианты:
1. Каждый ``PublicPage.path`` в ``apps/frontend/seo/pages.py`` имеет маршрут
   в ``FRONTEND_ROUTES`` (apps/frontend/ui/app/frontend-routes.ts).
2. Каждый публичный маршрут лендинга (``LANDING_ROUTE_KEYS``, без параметров)
   присутствует в ``PUBLIC_PAGES`` — новая маркетинговая страница без записи
   в реестре не попадёт в sitemap/llms/снапшоты.
3. Каждый путь ``PUBLIC_PAGES`` покрыт анонимным ``RouteRule`` в
   ``core/middleware/auth/route_config.py`` — иначе краулер упрётся в auth.
4. ``/en`` и ``/en/*`` — анонимные правила (английское зеркало).
5. ``PublicPage.route_key`` существует в ``FRONTEND_ROUTES`` и его path
   совпадает с ``PublicPage.path`` — опечатка в ключе ломает паритет.
6. ``routes.<route_key>`` есть в ``frontend.json`` обеих локалей — JSON-LD
   берёт оттуда nav-тайтлы breadcrumb.
7. Страницы продуктов и отраслевых решений имеют запись ``<key>`` в
   ``frontend_products.json`` обеих локалей с ``meta_title``/``meta_description``
   для серверной меты. Решение принадлежит продукту и не объявляет SoftwareApplication.
8. ``ownsDocumentMeta`` на роуте ↔ вид страницы: product/solution/legal/support/about
   и ``blog-post`` синкают document meta сами (``PublicDocumentMetaSyncController``),
   app-level ``_syncPublicHtmlMeta`` их пропускает; на остальных публичных
   роутах флаг запрещён — иначе мету не пишет никто.
9. Cookie banner работает на производном ``PUBLIC_ROUTE_KEYS`` из
   ``frontend-routes.ts`` (импорт и ``.has(``) и не объявляет собственный
   список маршрутов — расходящаяся копия классификации невозможна конструктивно.
"""

from __future__ import annotations

import re
import sys

from pydantic import TypeAdapter

from core.types import JsonObject
from scripts.gates.kit import REPO_ROOT, report
from scripts.gates.spa_routes import SpaRoute, landing_route_keys, parse_spa_routes

COOKIE_BANNER_TS = (
    REPO_ROOT
    / "apps"
    / "frontend"
    / "ui"
    / "components"
    / "landing"
    / "cookie-consent-banner.ts"
)
ROUTE_CONFIG = REPO_ROOT / "core" / "middleware" / "auth" / "route_config.py"
TRANSLATIONS = REPO_ROOT / "core" / "i18n" / "translations"

_ROUTE_RULE_RE: re.Pattern[str] = re.compile(r'RouteRule\("([^"]+)"[^)]*auth_required=False')
_JSON_OBJECT_ADAPTER: TypeAdapter[JsonObject] = TypeAdapter(JsonObject)

# Виды страниц, чьи компоненты сами пишут document meta —
# их роутам нужен ownsDocumentMeta: true, чтобы app-level sync не дублировал.
_SELF_MANAGED_META_KINDS = ("product", "solution", "legal", "support", "about")
# Параметризованный роут вне реестра: пост блога берёт мету из API-ответа.
_SELF_MANAGED_EXTRA_ROUTES = ("blog-post",)


def _spa_routes() -> dict[str, tuple[str, bool]]:
    """route_key → (path, ownsDocumentMeta) из общего парсера реестра."""
    return {
        key: (route.path, route.owns_document_meta) for key, route in parse_spa_routes().items()
    }


def _landing_route_paths(
    spa_routes: dict[str, SpaRoute], routes: dict[str, tuple[str, bool]]
) -> set[str]:
    """Пути маркетингового поддерева landing без параметризованных роутов."""
    keys = landing_route_keys(spa_routes)
    return {routes[key][0] for key in keys if key in routes and ":" not in routes[key][0]}


def _anonymous_patterns() -> list[str]:
    text = ROUTE_CONFIG.read_text(encoding="utf-8")
    found: list[str] = _ROUTE_RULE_RE.findall(text)
    return found


def _i18n_bundle(locale: str, namespace: str) -> JsonObject:
    path = TRANSLATIONS / locale / f"{namespace}.json"
    if not path.is_file():
        raise RuntimeError(f"нет i18n-бандла {path}")
    return _JSON_OBJECT_ADAPTER.validate_json(path.read_text(encoding="utf-8"))


def _covered(path: str, patterns: list[str]) -> bool:
    """Путь ``a/b`` покрыт правилом ``/a/b`` или ``/a/*`` (префикс-глоб)."""
    target = "/" + path.strip("/")
    for pattern in patterns:
        if pattern.endswith("*"):
            if target.startswith(pattern[:-1]):
                return True
        elif target == pattern or target == pattern.rstrip("/"):
            return True
    return False


def main() -> int:
    sys.path.insert(0, str(REPO_ROOT))
    from apps.frontend.seo.pages import PUBLIC_PAGES

    errors: list[str] = []
    routes = _spa_routes()
    spa_paths = {path for path, _owns in routes.values()}
    public_paths = {page.path for page in PUBLIC_PAGES}
    registry = parse_spa_routes()
    landing_paths = _landing_route_paths(registry, routes)
    patterns = _anonymous_patterns()

    route_bundles = {loc: _i18n_bundle(loc, "frontend") for loc in ("ru", "en")}
    product_bundles = {loc: _i18n_bundle(loc, "frontend_products") for loc in ("ru", "en")}

    for page in PUBLIC_PAGES:
        if (page.kind == "solution") != page.path.startswith("solutions/"):
            errors.append(f"'{page.path}': путь solutions/<slug> требует kind=solution")
        if page.kind == "solution":
            route = registry.get(page.route_key)
            parent = registry.get(route.parent) if route and route.parent else None
            if parent is None or not parent.path.startswith("products/"):
                errors.append(f"'{page.path}': родителем решения должен быть продукт")
            if "software_app" in page.ld:
                errors.append(f"'{page.path}': решение не регистрируется как SoftwareApplication")
        if page.path and page.path not in spa_paths:
            errors.append(f"public page '{page.path}' без маршрута в FRONTEND_ROUTES")
        if not _covered(page.path, patterns):
            errors.append(f"public page '{page.path}' не покрыт анонимным RouteRule")
        route_entry = routes.get(page.route_key)
        if route_entry is None:
            errors.append(f"route_key '{page.route_key}' ('{page.path}') нет в FRONTEND_ROUTES")
        else:
            spa_path, owns_meta = route_entry
            if spa_path != page.path:
                errors.append(
                    f"route_key '{page.route_key}' ведёт на '{spa_path}', а не '{page.path}'"
                )
            owns_expected = page.kind in _SELF_MANAGED_META_KINDS
            if owns_meta != owns_expected:
                state = "есть" if owns_meta else "нет"
                errors.append(
                    f"route '{page.route_key}' ({page.kind}): ownsDocumentMeta {state}, нужен {'false' if not owns_expected else 'true'}"
                )
        for loc in ("ru", "en"):
            routes_obj = route_bundles[loc].get("routes")
            if not isinstance(routes_obj, dict) or page.route_key not in routes_obj:
                errors.append(f"routes.{page.route_key} нет в frontend.json ({loc})")
            if page.kind in ("product", "solution"):
                product_key = page.path.rsplit("/", 1)[-1]
                product = product_bundles[loc].get(product_key)
                required = ["meta_title", "meta_description"]
                if page.kind == "solution":
                    required.extend(("nav_description", "lead_comment", "hero_title", "hero_description"))
                    if page.route_key != f"solution-{product_key}" or f"products/{product_key}" in public_paths:
                        errors.append(f"'{page.path}': нужен отдельный slug решения и ключ solution-<slug>")
                    if route_entry and registry[page.route_key].parent == "product-shop":
                        required.extend((
                            "example_item", "example_options", "example_fulfillment", "product_alt", "order_alt",
                        ))
                    if route_entry and registry[page.route_key].parent == "product-agents":
                        required.extend(("question_alt", "details_alt", "draft_alt"))
                for key in required:
                    if not isinstance(product, dict) or not product.get(key):
                        errors.append(f"frontend_products.{product_key}.{key} отсутствует ({loc})")

    for path in sorted(landing_paths):
        if path not in public_paths:
            errors.append(f"LANDING маршрут '{path}' отсутствует в PUBLIC_PAGES (seo/pages.py)")

    for rule in ("/en", "/en/*"):
        if rule not in patterns:
            errors.append(f"нет анонимного RouteRule '{rule}' для английского зеркала")

    banner_src = COOKIE_BANNER_TS.read_text(encoding="utf-8")
    if "PUBLIC_ROUTE_KEYS" not in banner_src or "frontend-routes" not in banner_src:
        errors.append("cookie banner не импортирует общий PUBLIC_ROUTE_KEYS из frontend-routes")
    if "PUBLIC_ROUTE_KEYS.has(" not in banner_src:
        errors.append("cookie banner не классифицирует маршруты через PUBLIC_ROUTE_KEYS.has(")
    if re.search(r"new Set\(\[\s*'[a-z-]+'", banner_src):
        errors.append("cookie banner объявляет собственный список маршрутов — дрейф копии классификации")

    expected_self_managed = {
        page.route_key for page in PUBLIC_PAGES if page.kind in _SELF_MANAGED_META_KINDS
    } | set(_SELF_MANAGED_EXTRA_ROUTES)
    for key, (_path, owns_meta) in routes.items():
        if owns_meta and key not in expected_self_managed:
            errors.append(
                f"route '{key}': ownsDocumentMeta на роуте без собственного sync meta"
            )
    for key in _SELF_MANAGED_EXTRA_ROUTES:
        if key in routes and not routes[key][1]:
            errors.append(f"route '{key}': страница синкает мету сама, нужен ownsDocumentMeta")

    return report("check_public_pages_canon", errors)


if __name__ == "__main__":
    sys.exit(main())
