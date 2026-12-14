"""JSON-LD графы публичных страниц: Organization/WebSite/SoftwareApplication/FAQ/Breadcrumb.

Тексты берутся из тех же i18n-бандлов, что видит пользователь
(``core/i18n/translations/<locale>/``), — канонических дублей не создаём.
"""

from __future__ import annotations

import json
from functools import lru_cache

from apps.frontend.seo.blog_files import repo_root
from apps.frontend.seo.pages import (
    PUBLIC_PRODUCT_KEYS,
    PublicPage,
    SeoLocale,
    page_url,
    public_page_for_path,
)
from core.config.models import PlatformBrandConfig
from core.types import JsonObject, parse_json_object

LOGO_PATH = "/static/core/assets/service_logos/frontend_logo.svg"
OG_IMAGE_PATH = "/static/frontend/assets/images/main_img.png"


@lru_cache(maxsize=8)
def _translations(namespace: str, locale: SeoLocale) -> JsonObject:
    path = repo_root() / "core" / "i18n" / "translations" / locale / f"{namespace}.json"
    if not path.is_file():
        return {}
    return parse_json_object(path.read_text(encoding="utf-8"))


def _bundle_object(bundle: JsonObject, key: str) -> JsonObject:
    value = bundle.get(key)
    if isinstance(value, dict):
        return value
    return {}


def _interpolate_brand(text: str, brand: PlatformBrandConfig) -> str:
    """Brand-vars плейсхолдеры i18n — те же имена, что интерполирует SPA (`getPlatformI18nVars`).

    Серверный рендер обязан выдавать конечные строки: сырой ``{platformName}``
    в head или JSON-LD — утечка разметки в индекс.
    """
    return (
        text.replace("{platformName}", brand.platform_name)
        .replace("{supportEmail}", brand.support_email)
        .replace("{modelsProductName}", brand.models_product_name)
        .replace("{voiceProductName}", brand.voice_product_name)
        .replace("{llmsDisplayLabel}", brand.llms_display_label)
        .replace("{flowsProductLabel}", brand.flows_product_label)
    )


def route_title(page: PublicPage, locale: SeoLocale, brand: PlatformBrandConfig) -> str:
    """Локализованный nav-тайтл — тот же ``routes.<route_key>``, что видит SPA.

    Ключа нет → KeyError: гейт ``public_pages_canon`` ловит пропуск в CI,
    рантайм честно падает в postprocess (alert + SPA-fallback), а не отдаёт
    JSON-LD с деградированным тайтлом.
    """
    routes = _bundle_object(_translations("frontend", locale), "routes")
    return _interpolate_brand(str(routes[page.route_key]), brand)


def _product_bundle(page: PublicPage, locale: SeoLocale) -> JsonObject:
    """Запись ``frontend_products.<key>``: ключ — slug продукта или отраслевого решения."""
    return _bundle_object(
        _translations("frontend_products", locale), page.path.rsplit("/", 1)[-1]
    )


def product_document_meta(
    page: PublicPage, brand: PlatformBrandConfig, locale: SeoLocale
) -> tuple[str, str]:
    """프로덕트 페이지의 문서 메타: ``meta_title | 플랫폼명`` + ``meta_description``.

    SPA가 ``applyPublicDocumentMeta``로 쓰는 것과 같은 포맷·같은
    ``frontend_products`` 번들 — 스냅샷 postprocess가 head를 확정값으로
    덮을 때 쓴다.
    """
    product = _product_bundle(page, locale)
    meta_title = _interpolate_brand(str(product["meta_title"]), brand)
    title = f"{meta_title} | {brand.platform_name}"
    return title, _interpolate_brand(str(product["meta_description"]), brand)


def product_marketing_names(locale: SeoLocale, brand: PlatformBrandConfig) -> tuple[str, ...]:
    """Маркетинговые имена продуктов (``AI Studio``, ``NetWorkle``…) из
    ``frontend_products.<key>.meta_title`` — первый сегмент до `` — ``.
    Список деривится из ``PUBLIC_PRODUCT_KEYS``: новая продуктовая страница
    попадает сюда автоматически."""
    bundle = _translations("frontend_products", locale)
    return tuple(
        _interpolate_brand(str(_bundle_object(bundle, key)["meta_title"]), brand).split(" — ", 1)[0]
        for key in PUBLIC_PRODUCT_KEYS
    )



def _organization(brand: PlatformBrandConfig, seo_base_url: str) -> JsonObject:
    return {
        "@type": "Organization",
        "@id": f"{seo_base_url}/#organization",
        "name": brand.platform_name,
        "url": f"{seo_base_url}/",
        "logo": f"{seo_base_url}{LOGO_PATH}",
    }


def _website(brand: PlatformBrandConfig, seo_base_url: str, locale: SeoLocale) -> JsonObject:
    products = ", ".join(product_marketing_names(locale, brand))
    description = (
        f"{brand.platform_name} — business automation platform: {products}."
        if locale == "en"
        else f"{brand.platform_name} — платформа автоматизации бизнеса: {products}."
    )
    return {
        "@type": "WebSite",
        "@id": f"{seo_base_url}/#website",
        "name": brand.platform_name,
        "url": f"{seo_base_url}/",
        "inLanguage": locale,
        "description": description,
        "publisher": {"@id": f"{seo_base_url}/#organization"},
    }


def _software_app(
    brand: PlatformBrandConfig,
    seo_base_url: str,
    page: PublicPage,
    locale: SeoLocale,
) -> JsonObject:
    if page.kind == "product":
        product = _product_bundle(page, locale)
        title = _interpolate_brand(str(product["meta_title"]), brand)
        description = _interpolate_brand(str(product["meta_description"]), brand)
    else:
        title = brand.platform_name
        products = ", ".join(product_marketing_names(locale, brand))
        description = (
            f"Business automation platform: {products}."
            if locale == "en"
            else f"Платформа автоматизации бизнеса: {products}."
        )
    app: JsonObject = {
        "@type": "SoftwareApplication",
        "name": title,
        "applicationCategory": "BusinessApplication",
        "operatingSystem": "Web",
        "url": page_url(seo_base_url, page.path, locale),
        "description": description,
        "inLanguage": locale,
        "publisher": {"@id": f"{seo_base_url}/#organization"},
    }
    return app


def _faq_graph(locale: SeoLocale, brand: PlatformBrandConfig) -> JsonObject | None:
    bundle = _translations("landing", locale)
    faq = bundle.get("faq")
    if not isinstance(faq, dict):
        return None
    slots: list[tuple[str, str]] = []
    i = 1
    while True:
        q = faq.get(f"slot{i}_q")
        a = faq.get(f"slot{i}_a")
        if not isinstance(q, str) or not isinstance(a, str) or not q.strip() or not a.strip():
            break
        slots.append((_interpolate_brand(q, brand), _interpolate_brand(a, brand)))
        i += 1
    if not slots:
        return None
    return {
        "@type": "FAQPage",
        "mainEntity": [
            {
                "@type": "Question",
                "name": q,
                "acceptedAnswer": {"@type": "Answer", "text": a},
            }
            for q, a in slots
        ],
    }


def _breadcrumb(seo_base_url: str, page: PublicPage, locale: SeoLocale, brand: PlatformBrandConfig) -> JsonObject:
    routes = _bundle_object(_translations("frontend", locale), "routes")
    title = route_title(page, locale, brand)
    items: list[JsonObject] = [
        {
            "@type": "ListItem",
            "position": 1,
            "name": str(routes["landing"]),
            "item": page_url(seo_base_url, "", locale),
        },
    ]
    # Промежуточные уровни — только реальные публичные страницы реестра
    # (``products``, ``demo``…): фейковый уровень со ссылкой на главную
    # не добавляем; появится листинг — crumb деривнётся сам.
    prefix = ""
    for segment in page.path.split("/")[:-1]:
        prefix = f"{prefix}/{segment}".strip("/")
        parent = public_page_for_path(prefix)
        if parent is not None:
            items.append(
                {
                    "@type": "ListItem",
                    "position": len(items) + 1,
                    "name": route_title(parent, locale, brand),
                    "item": page_url(seo_base_url, parent.path, locale),
                }
            )
    items.append(
        {
            "@type": "ListItem",
            "position": len(items) + 1,
            "name": title,
            "item": page_url(seo_base_url, page.path, locale),
        }
    )
    return {"@type": "BreadcrumbList", "itemListElement": items}


def build_ld_graph(
    page: PublicPage, *, brand: PlatformBrandConfig, seo_base_url: str, locale: SeoLocale
) -> JsonObject | None:
    """JSON-LD @graph страницы по её ``ld`` видам; ``None`` — граф не нужен."""
    if not page.ld:
        return None
    graph: list[JsonObject] = []
    if "website" in page.ld or "organization" in page.ld:
        graph.append(_website(brand, seo_base_url, locale))
        graph.append(_organization(brand, seo_base_url))
    if "software_app" in page.ld:
        graph.append(_software_app(brand, seo_base_url, page, locale))
    if "faq" in page.ld:
        faq = _faq_graph(locale, brand)
        if faq is not None:
            graph.append(faq)
    if "blog" in page.ld:
        graph.append(
            {
                "@type": "Blog",
                "name": f"{brand.platform_name} Blog"
                if locale == "en"
                else f"Блог {brand.platform_name}",
                "url": page_url(seo_base_url, page.path, locale),
                "inLanguage": locale,
                "publisher": {"@id": f"{seo_base_url}/#organization"},
            }
        )
    if "breadcrumb" in page.ld:
        graph.append(_breadcrumb(seo_base_url, page, locale, brand))
    if not graph:
        return None
    return {"@context": "https://schema.org", "@graph": graph}


def render_ld_script(
    page: PublicPage, *, brand: PlatformBrandConfig, seo_base_url: str, locale: SeoLocale
) -> str:
    """``<script type="application/ld+json">…</script>`` для вставки в head."""
    graph = build_ld_graph(page, brand=brand, seo_base_url=seo_base_url, locale=locale)
    if graph is None:
        return ""
    body = json.dumps(graph, ensure_ascii=False).replace("</", "<\\/")
    return f'<script type="application/ld+json" id="seo-ld-json">{body}</script>'


def build_ld_json(
    page: PublicPage, *, brand: PlatformBrandConfig, seo_base_url: str, locale: SeoLocale
) -> str:
    """Alias для тестов: JSON-строка графа (без script-обёртки)."""
    graph = build_ld_graph(page, brand=brand, seo_base_url=seo_base_url, locale=locale)
    return "" if graph is None else json.dumps(graph, ensure_ascii=False)
