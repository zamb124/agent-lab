"""Реестр публичных индексируемых страниц — единый источник sitemap, llms.txt и снапшотов.

Любая новая публичная маркетинговая страница добавляется сюда (и как public route
в ``frontend-app.ts``); гейт ``public_pages_canon`` проверяет паритет двух списков.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Literal

from pydantic import TypeAdapter

PublicPageKind = Literal[
    "landing", "product", "solution", "legal", "support", "demo", "blog", "about", "search"
]

LdKind = Literal["website", "organization", "software_app", "faq", "blog", "breadcrumb"]

SeoLocale = Literal["ru", "en"]

SEO_LOCALES: tuple[SeoLocale, ...] = ("ru", "en")


@dataclass(frozen=True)
class PublicPage:
    """Одна индексируемая страница маркетинга.

    ``path`` — без ведущего слэша; ``""`` — корень лендинга.
    ``route_key`` — ключ маршрута из ``FRONTEND_ROUTES`` (``product-rag``,
    ``cookie-consent``…): по нему берётся локализованный nav-тайтл из
    ``i18n routes.*`` и гейт сверяет паритет key↔path.
    ``ld`` — типы JSON-LD сущностей, которые снапшот-конвейер вставляет в head.
    ``sitemap_image`` — включать ли страницу в ``<image:image>`` маркетинг-карты
    (hero-страницы с визуалом); og:image мета-тег ставится всем безусловно.
    ``wait_selector`` — маркер готовности контента для пререндера (Playwright
    pierces shadow DOM); новая страница без ``landing-footer`` задаёт свой.
    """

    path: str
    kind: PublicPageKind
    priority: str
    changefreq: str
    sitemap_image: bool
    ld: tuple[LdKind, ...]
    route_key: str
    wait_selector: str = "landing-footer"


PUBLIC_PAGES: tuple[PublicPage, ...] = (
    PublicPage(
        "", "landing", "0.90", "weekly", True,
        ("website", "organization", "software_app", "faq"), route_key="landing",
    ),
    PublicPage("search", "search", "0.60", "weekly", False, ("website",), route_key="search"),
    PublicPage(
        "products/worktracker", "product", "0.90", "weekly", True,
        ("software_app", "breadcrumb"), route_key="product-worktracker",
    ),
    PublicPage(
        "products/stock", "product", "0.90", "weekly", True,
        ("software_app", "breadcrumb"), route_key="product-stock",
    ),
    PublicPage(
        "products/linnex-agent", "product", "0.90", "weekly", True,
        ("software_app", "breadcrumb"), route_key="product-linnex-agent",
    ),
    PublicPage(
        "products/agents", "product", "0.90", "weekly", True,
        ("software_app", "breadcrumb"), route_key="product-agents",
    ),
    PublicPage(
        "products/ai-router", "product", "0.90", "weekly", True,
        ("software_app", "breadcrumb"), route_key="product-ai-router",
    ),
    PublicPage(
        "products/memory", "product", "0.90", "weekly", True,
        ("software_app", "faq", "breadcrumb"), route_key="product-memory",
    ),
    PublicPage(
        "products/networkle", "product", "0.90", "weekly", True,
        ("software_app", "breadcrumb"), route_key="product-networkle",
    ),
    PublicPage(
        "products/sync", "product", "0.90", "weekly", True,
        ("software_app", "breadcrumb"), route_key="product-sync",
    ),
    PublicPage(
        "products/documents", "product", "0.90", "weekly", True,
        ("software_app", "breadcrumb"), route_key="product-documents",
    ),
    PublicPage(
        "products/geo", "product", "0.90", "weekly", True,
        ("software_app", "breadcrumb"), route_key="product-geo",
    ),
    PublicPage(
        "products/wiki", "product", "0.90", "weekly", True,
        ("software_app", "breadcrumb"), route_key="product-wiki",
    ),
    PublicPage(
        "products/shop", "product", "0.90", "weekly", True,
        ("software_app", "breadcrumb"), route_key="product-shop",
    ),
    PublicPage(
        "solutions/restaurant", "solution", "0.90", "weekly", True,
        ("breadcrumb",), route_key="solution-restaurant",
    ),
    PublicPage(
        "solutions/coffee-shop", "solution", "0.90", "weekly", True,
        ("breadcrumb",), route_key="solution-coffee-shop",
    ),
    PublicPage(
        "solutions/flowers", "solution", "0.90", "weekly", True,
        ("breadcrumb",), route_key="solution-flowers",
    ),
    PublicPage(
        "solutions/lawyer", "solution", "0.90", "weekly", True,
        ("breadcrumb",), route_key="solution-lawyer",
    ),
    PublicPage("policy", "legal", "0.30", "monthly", False, (), route_key="policy"),
    PublicPage("terms", "legal", "0.30", "monthly", False, (), route_key="terms"),
    PublicPage("cookies", "legal", "0.30", "monthly", False, (), route_key="cookies"),
    PublicPage(
        "consent/cookies", "legal", "0.30", "monthly", False, (), route_key="cookie-consent"
    ),
    PublicPage(
        "support", "support", "0.65", "monthly", False, ("breadcrumb",), route_key="support"
    ),
    PublicPage(
        "demo/digital-workers", "demo", "0.70", "weekly", True,
        ("software_app", "breadcrumb"), route_key="digital-workers",
    ),
    PublicPage(
        "blog", "blog", "0.60", "weekly", False, ("blog", "breadcrumb"), route_key="blog"
    ),
    PublicPage(
        "about", "about", "0.55", "monthly", False,
        ("organization", "breadcrumb"), route_key="about",
    ),
    PublicPage(
        "roadmap", "about", "0.55", "monthly", False, ("breadcrumb",), route_key="roadmap"
    ),
)

PUBLIC_PAGE_PATHS: frozenset[str] = frozenset(page.path for page in PUBLIC_PAGES)

# Ключи продуктов — последний сегмент ``products/<key>`` для kind="product"
# в порядке реестра; единый источник для Literal-полей моделей и i18n-бандлов.
PUBLIC_PRODUCT_KEYS: tuple[str, ...] = tuple(
    page.path.rsplit("/", 1)[-1] for page in PUBLIC_PAGES if page.kind == "product"
)

# Enum-форма ключей для pydantic-полей: OpenAPI получает enum, контракт
# расширяется реестром без правки моделей.
class ProductKey(StrEnum):
    """Ключи публичных продуктов платформы — pydantic-контракт и OpenAPI-enum."""

    LINNEX_AGENT = "linnex-agent"
    AGENTS = "agents"
    AI_ROUTER = "ai-router"
    MEMORY = "memory"
    NETWORKLE = "networkle"
    SYNC = "sync"
    DOCUMENTS = "documents"
    GEO = "geo"
    WIKI = "wiki"
    SHOP = "shop"
    WORKTRACKER = "worktracker"
    STOCK = "stock"


# Реестр страниц — источник истины; enum должен покрывать ровно его ключи.
assert {page.path.rsplit("/", 1)[-1] for page in PUBLIC_PAGES if page.kind == "product"} == {
    key.value for key in ProductKey
}, "ProductKey не синхронизирован с PUBLIC_PAGES"


def public_page_for_path(path: str) -> PublicPage | None:
    """Запись реестра для пути без ведущего слэша; ``None`` — не индексируемый маршрут."""
    normalized = path.strip("/")
    for page in PUBLIC_PAGES:
        if page.path == normalized:
            return page
    return None


def localized_marketing_path(path: str, locale: SeoLocale) -> str:
    """Публичный URL-путь в локали: ``products/rag`` → ``en/products/rag`` для en."""
    normalized = path.strip("/")
    if locale == "en":
        return f"en/{normalized}" if normalized else "en"
    return normalized


def page_url(seo_base_url: str, path: str, locale: SeoLocale) -> str:
    """Абсолютный canonical-URL страницы в локали."""
    localized = localized_marketing_path(path, locale)
    return f"{seo_base_url}/{localized}" if localized else f"{seo_base_url}/"


_PAGE_IMAGES = TypeAdapter(dict[str, str]).validate_json(Path(__file__).with_name("previews.json").read_bytes())


def preview_path(path: str, locale: SeoLocale) -> str:
    """Одна и та же обложка для карточек соцсетей и карты сайта."""
    image = _PAGE_IMAGES.get(path)
    if image is None:
        return "/static/frontend/assets/images/main_img.png"
    return "/static/frontend/assets/images/land/optimized/" + image.format(locale=locale)
