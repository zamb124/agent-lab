"""Юнит-тесты SEO-пакета: реестр страниц, sitemap, postprocess, JSON-LD, llms."""

from __future__ import annotations

import json
import re
from pathlib import Path

import httpx2
import pytest

from apps.frontend.seo.ld_json import build_ld_graph, render_ld_script
from apps.frontend.seo.llms import build_llms_txt
from apps.frontend.seo.meta import render_index_html, webmaster_html
from apps.frontend.seo.pages import (
    PUBLIC_PAGES,
    PUBLIC_PRODUCT_KEYS,
    SEO_LOCALES,
    localized_marketing_path,
    preview_path,
    public_page_for_path,
)
from apps.frontend.seo.postprocess import postprocess_snapshot
from apps.frontend.seo.robots import build_robots_txt
from apps.frontend.seo.sitemap import (
    build_blog_sitemap_xml,
    build_marketing_sitemap_xml,
    build_sitemap_index_xml,
)
from apps.frontend.seo.validate_page import page_errors
from core.config.models import PlatformBrandConfig
from core.identity.mcp_clients import AI_CATALOG_PATH, REGISTRY_URL, RESOURCE_PATH, SERVER_CARD_PATH
from core.platform_brand.resolver import resolve_brand_or_primary, resolve_seo_base_url
from core.types import JsonObject, parse_json_object
from scripts.docs.prepare import build_mcp_catalog
from scripts.seo.index_now import changed_urls
from scripts.seo.seo_smoke import Check, check_documentation


def test_webmaster_verification_is_scoped_to_the_brand_home() -> None:
    brands = {"example.org": _brand().model_copy(update={"yandex_verification": "0123456789abcdef"})}
    html = "<html><head></head><body></body></html>"
    result = webmaster_html(html, host="example.org", path="/", brands=brands)
    assert '<meta name="yandex-verification" content="0123456789abcdef" /></head>' in result
    assert webmaster_html(result, host="example.org", path="/", brands=brands) == result
    for host, path in (("tenant.example.org", "/"), ("mirror.org", "/"), ("example.org", "/en")):
        assert webmaster_html(html, host=host, path=path, brands=brands) == html


def _seo_base() -> str:
    return resolve_seo_base_url()


def _brand() -> PlatformBrandConfig:
    return resolve_brand_or_primary(None)


def test_public_pages_registry_is_sane() -> None:
    paths = [page.path for page in PUBLIC_PAGES]
    assert len(paths) == len(set(paths)), "дубликаты путей в PUBLIC_PAGES"
    assert "" in paths, "нет корневого лендинга"
    for path in paths:
        assert path == path.strip("/"), f"лишние слэши в '{path}'"
        assert not path.startswith("en"), "en-локаль не хранится в path"


def test_public_page_for_path() -> None:
    assert public_page_for_path("") is not None
    assert public_page_for_path("/products/documents/") is not None
    assert public_page_for_path("products/rag") is None
    assert public_page_for_path("dashboard") is None
    assert public_page_for_path("login") is None


def test_localized_marketing_path() -> None:
    assert localized_marketing_path("products/documents", "ru") == "products/documents"
    assert localized_marketing_path("products/documents", "en") == "en/products/documents"
    assert localized_marketing_path("", "en") == "en"
    assert localized_marketing_path("", "ru") == ""


def test_sitemap_index_lists_children() -> None:
    xml = build_sitemap_index_xml(_seo_base(), [("/a.xml", "2026-01-01"), ("/b.xml", None)])
    assert xml.startswith('<?xml version="1.0"')
    assert "<sitemapindex" in xml
    assert f"{_seo_base()}/a.xml" in xml and f"{_seo_base()}/b.xml" in xml
    assert xml.count("<lastmod>") == 1


def test_marketing_sitemap_has_hreflang_and_images() -> None:
    xml = build_marketing_sitemap_xml(_seo_base(), lastmod="2026-01-01")
    assert f"{_seo_base()}/products/agents" in xml
    assert f"{_seo_base()}/en/products/agents" in xml
    assert 'hreflang="x-default"' in xml
    assert "image:image" in xml
    for page in PUBLIC_PAGES:
        assert f"/{page.path}" in xml or page.path == "", f"нет {page.path}"


def test_blog_sitemap_entries() -> None:
    xml = build_blog_sitemap_xml(
        _seo_base(),
        [
            ("blog/post-a", "en/blog/post-a", "2026-01-10", "/static/frontend/assets/images/blog/post-a/cover.png"),
            ("blog/post-b", None, "2026-01-11", None),
        ],
    )
    assert f"{_seo_base()}/blog/post-a" in xml
    assert f"{_seo_base()}/en/blog/post-a" in xml
    # hreflang-пары RU↔EN и x-default у поста с английской версией.
    assert 'hreflang="x-default"' in xml
    assert f'hreflang="en" href="{_seo_base()}/en/blog/post-a"' in xml
    # Пост без EN — единственный URL, без alternate-ссылок на несуществующую локаль.
    assert f"{_seo_base()}/en/blog/post-b" not in xml
    assert xml.count(f'href="{_seo_base()}/blog/post-b"') == 1
    # Обложка поста — image:image в обеих локалях; пост без обложки — без image-блока.
    cover_loc = f"<image:loc>{_seo_base()}/static/frontend/assets/images/blog/post-a/cover.png</image:loc>"
    assert xml.count(cover_loc) == 2
    assert 'xmlns:image=' in xml


def test_blog_build_produces_figures_and_covers() -> None:
    """Движок статей: inline-кадры — figure+figcaption+размеры, обложка — og:image и RSS enclosure."""
    from scripts.seo.blog_build import build

    index = build()
    assert index, "blog пуст — ожидается хотя бы один пост"
    seo_dist = Path(__file__).resolve().parents[2] / "seo-dist"
    for entry in index:
        slug = str(entry["slug"])
        cover = entry.get("cover")
        assert isinstance(cover, str) and cover.startswith("/static/frontend/assets/images/blog/"), (
            f"{slug}: в index.json нет web-пути обложки"
        )
        page_html = (seo_dist / "blog" / slug / "index.html").read_text(encoding="utf-8")
        assert f'og:image" content="{_seo_base()}{cover}"' in page_html, f"{slug}: og:image не обложка"
        assert '<figure class="cover">' in page_html, f"{slug}: нет hero-обложки"
        body_html = (seo_dist / "blog" / slug / "body.html").read_text(encoding="utf-8")
        for img_src in re.findall(r'<img src="([^"]+)"', body_html):
            assert img_src.startswith("/static/frontend/assets/images/blog/"), (
                f"{slug}: img {img_src} не переписан в /static/frontend"
            )
        assert 'width="' in body_html or "<img" not in body_html, f"{slug}: кадры без размеров"
    feed = (seo_dist / "blog" / "feed.xml").read_text(encoding="utf-8")
    assert feed.count("<enclosure ") >= 1, "RSS без enclosure обложек"
    parsed = json.loads((seo_dist / "blog" / "index.json").read_text(encoding="utf-8"))
    assert all(item.get("cover") for item in parsed), "index.json без cover у части постов"


def test_robots_txt_structure() -> None:
    body = build_robots_txt(_seo_base())
    assert "User-agent: *" in body
    assert "Allow: /" in body
    assert "Disallow: /api/" in body
    assert "Disallow: /login" in body
    assert "Disallow: /en/login" in body
    assert "Disallow: /en/dashboard" in body
    for section in body.split("User-agent: ")[1:]:
        rules = section.splitlines()
        for prefix in ("", "/en"):
            assert f"Disallow: {prefix}/ai-router" in rules
            assert f"Disallow: {prefix}/products/ai-router" not in rules
    assert "GPTBot" in body and "ClaudeBot" in body and "PerplexityBot" in body
    assert body.rstrip().endswith(f"Sitemap: {_seo_base()}/sitemap.xml")


def test_llms_txt_points_to_docs() -> None:
    body = build_llms_txt(_seo_base(), _brand())
    assert "documentation/llms.txt" in body
    assert "documentation/llms-full.txt" in body
    assert f"{_seo_base()}/documentation/mcp/" in body
    assert f"{_seo_base()}/documentation/en/mcp/" in body
    assert f"{_seo_base()}/documentation/mcp-tools.json" in body
    assert f"{_seo_base()}/documentation/en/mcp-tools.json" in body
    assert f"`{_seo_base()}/mcp`" in body
    assert "io.linnex%2Flinnex/versions/latest" in body
    assert "io.linnex/linnex" in body
    other = build_llms_txt("https://example.org", _brand().model_copy(update={"mcp_registry_auth": ""}))
    assert "io.linnex" not in other and "github.com/zamb124" not in other
    for path in (AI_CATALOG_PATH, SERVER_CARD_PATH):
        assert f"({_seo_base()}{path})" in body and path not in other
    assert "## Docs" in body and "## Pages" in body


@pytest.mark.parametrize(
    ("defect", "failures"),
    [
        ("ok", 0), ("canonical", 1), ("index", 1), ("noindex", 1), ("header", 1),
        ("registry", 1), ("tools", 1), ("fallback", 1), ("locale", 1), ("sitemap", 1),
        ("memory-guide", 1), ("old-url", 1), ("prompt-page", 1), ("prompt-schema", 1),
        ("card", 1), ("catalog", 1), ("endpoint", 1),
    ],
)
def test_mcp_docs_monitor(defect: str, failures: int, tmp_path: Path) -> None:
    base = _seo_base()
    children: list[tuple[str, str | None]] = [
        ("/documentation/sitemap.xml", None), ("/documentation/en/sitemap.xml", None),
    ]
    index = build_sitemap_index_xml(base, children[:1] if defect == "index" else children)
    llms = build_llms_txt(base, _brand())
    if defect == "registry":
        llms = llms.replace(REGISTRY_URL, "")
    if defect == "card":
        llms = llms.replace(base + SERVER_CARD_PATH, "")
    if defect == "catalog":
        llms = llms.replace(base + AI_CATALOG_PATH, "")
    if defect == "endpoint":
        llms = llms.replace(f"`{base}{RESOURCE_PATH}`", "")
    if defect == "tools":
        llms = llms.replace(base + "/documentation/en/mcp-tools.json", "")
    if defect == "memory-guide":
        llms = llms.replace(base + "/documentation/en/memory/mcp/", "")
    pages: dict[str, httpx2.Response] = {}
    for language, prefix in (("ru", "/documentation/"), ("en", "/documentation/en/")):
        _ = build_mcp_catalog(language, tmp_path)
        catalog = parse_json_object((tmp_path / "mcp-tools.json").read_bytes())
        if language == "en" and defect == "locale":
            catalog["language"] = "ru"
        if language == "ru" and defect == "prompt-schema":
            del catalog["prompts"]
        pages[prefix + "mcp-tools.json"] = httpx2.Response(200, json=catalog)
        locations: list[str] = []
        for suffix in ("mcp/", "memory/mcp/", "mcp-prompts/"):
            path = prefix + suffix
            url = base + path
            broken = path == "/documentation/en/memory/mcp/"
            if not (broken and defect == "sitemap"):
                locations.append(f"<url><loc>{url}</loc><lastmod>2026-12-27</lastmod></url>")
            canonical = base if broken and defect == "canonical" else url
            blocked = '<meta content="noindex" name="robots">' if broken and defect == "noindex" else ""
            page = f'<link rel="canonical" href="{canonical}"><script type="application/ld+json">{{}}</script>{blocked}'
            endpoint = base + RESOURCE_PATH + ("/old" if broken and defect == "old-url" else "")
            page += f"<pre><code>{endpoint}\n</code></pre>"
            headers = {"X-Robots-Tag": "noindex"} if broken and defect == "header" else {}
            if suffix == "mcp-prompts/" and not (language == "en" and defect == "prompt-page"):
                page += (tmp_path / "mcp-prompts.md").read_text(encoding="utf-8")
            pages[path] = httpx2.Response(200, text=page, headers=headers)
        pages[prefix + "sitemap.xml"] = httpx2.Response(200, text="<urlset>" + "".join(locations) + "</urlset>")
    if defect == "fallback":
        pages["/documentation/mcp-tools.json"] = httpx2.Response(200, html="<html></html>")

    def get(request: httpx2.Request) -> httpx2.Response:
        assert request.method == "GET" and request.headers["host"] == "public.example"
        return pages[request.url.path]

    checks = Check()
    with httpx2.Client(base_url=base, transport=httpx2.MockTransport(get)) as client:
        check_documentation(checks, client, "public.example", index=index, llms=llms, mcp=True)
    assert checks.failed == failures
    assert checks.passed + checks.failed == 11


_SNAPSHOT_HTML = """<!DOCTYPE html>
<html lang="ru"><head>
<title>x</title>
<meta name="description" content="d">
<meta name="robots" content="index">
<link rel="canonical" href="https://linnex.io/products/documents">
<meta property="og:locale" content="ru_RU">
<meta property="og:url" content="https://linnex.io/products/documents">
<meta property="og:image" content="https://linnex.io/static/frontend/assets/images/main_img.png">
<meta name="twitter:image" content="https://linnex.io/static/frontend/assets/images/main_img.png">
<script type="application/ld+json">{"@context":"https://schema.org","@type":"WebSite"}</script>
</head><body><landing-footer></landing-footer></body></html>"""


def test_solutions_have_localized_meta_without_creating_products() -> None:
    for slug in ("restaurant", "coffee-shop", "flowers", "lawyer"):
        assert public_page_for_path(f"products/{slug}") is None
        assert slug not in PUBLIC_PRODUCT_KEYS
        page = public_page_for_path(f"solutions/{slug}")
        assert page is not None and page.kind == "solution"
        for locale in SEO_LOCALES:
            html = postprocess_snapshot(
                _SNAPSHOT_HTML, page=page, locale=locale, brand=_brand(), seo_base_url=_seo_base()
            )
            path = localized_marketing_path(page.path, locale)
            assert f'<link rel="canonical" href="{_seo_base()}/{path}">' in html
            expected = {
                "restaurant": "Shop для ресторана" if locale == "ru" else "Shop for restaurants",
                "lawyer": "Нейроюрист" if locale == "ru" else "Legal Assistant",
            }
            assert f"<title>{expected.get(slug, 'Shop')} " in html
            assert "SoftwareApplication" not in html
            assert "BreadcrumbList" in html


def test_postprocess_snapshot_rewrites_head() -> None:
    page = public_page_for_path("products/documents")
    assert page is not None
    html = postprocess_snapshot(
        _SNAPSHOT_HTML,
        page=page,
        locale="ru",
        brand=_brand(),
        seo_base_url=_seo_base(),
    )
    assert f'<link rel="canonical" href="{_seo_base()}/products/documents">' in html
    assert f'content="{_seo_base()}/products/documents"' in html
    assert 'hreflang="en"' in html and 'hreflang="x-default"' in html
    assert 'id="seo-ld-json"' in html
    assert html.count("application/ld+json") == 1
    # продуктовая страница: title/description выставляются из frontend_products
    # бандла, даже если снапшот захватил raw i18n-ключ до загрузки переводов
    assert "<title>Документы — совместное редактирование Office | Linnex</title>" in html
    assert 'og:title" content="Документы — совместное редактирование Office | Linnex"' in html
    assert "meta_title" not in html


def test_postprocess_snapshot_en_rewrites_links() -> None:
    page = public_page_for_path("")
    assert page is not None
    html = postprocess_snapshot(
        _SNAPSHOT_HTML.replace('href="/products/documents"', 'href="/products/documents"'),
        page=page,
        locale="en",
        brand=_brand(),
        seo_base_url=_seo_base(),
    )
    assert f'{_seo_base()}/en"' in html or f"{_seo_base()}/en<" in html or "en_US" in html
    assert '<html lang="en"' in html
    assert 'hreflang="en"' in html


_SNAPSHOT_LINKS_HTML = """<!DOCTYPE html>
<html lang="ru"><head>
<link rel="canonical" href="https://linnex.io/products/documents">
<meta name="robots" content="index">
</head><body>
<a href="/products/documents">p</a><a href="/blog/post-a">b</a>
<a href="/search?q=x">s</a><a href="/">h</a>
<a href="https://linnex.io/about">abs</a>
</body></html>"""


def test_postprocess_en_href_rewrite_covers_subpaths_and_queries() -> None:
    """en-снапшот: все публичные href получают /en-префикс — включая подпути
    (/blog/<slug>), ?query и canonical-абсолютные URL."""
    page = public_page_for_path("products/documents")
    assert page is not None
    html = postprocess_snapshot(
        _SNAPSHOT_LINKS_HTML,
        page=page,
        locale="en",
        brand=_brand(),
        seo_base_url=_seo_base(),
    )
    assert 'href="/en/products/documents"' in html
    assert 'href="/en/blog/post-a"' in html
    assert 'href="/en/search?q=x"' in html
    assert f"{_seo_base()}/en/about" in html


def _graph_types(graph: JsonObject) -> set[str]:
    nodes = graph["@graph"]
    assert isinstance(nodes, list)
    return {str(node["@type"]) for node in nodes if isinstance(node, dict)}


def test_ld_graph_shapes() -> None:
    landing = public_page_for_path("")
    assert landing is not None
    graph = build_ld_graph(landing, brand=_brand(), seo_base_url=_seo_base(), locale="ru")
    assert graph is not None
    types = _graph_types(graph)
    assert "WebSite" in types and "Organization" in types and "FAQPage" in types
    product = public_page_for_path("products/agents")
    assert product is not None
    script = render_ld_script(product, brand=_brand(), seo_base_url=_seo_base(), locale="en")
    assert 'id="seo-ld-json"' in script
    match = re.search(r">(.*)</script>", script)
    assert match is not None
    payload = parse_json_object(match.group(1))
    types = _graph_types(payload)
    assert "SoftwareApplication" in types and "BreadcrumbList" in types


def test_build_blog_sitemap_empty_ok() -> None:
    assert "<urlset" in build_blog_sitemap_xml(_seo_base(), [])


_INDEX_TEMPLATE = """<!DOCTYPE html>
<html lang="ru"><head>
<title>t</title>
<meta name="description" content="d">
<meta name="robots" content="index">
<link rel="canonical" href="https://example.invalid/">
<meta property="og:url" content="https://example.invalid/">
</head><body></body></html>"""


def test_render_index_html_canonical_per_path() -> None:
    """Регрессия: каждая публичная страница канонизируется на свой путь, не на корень."""
    html = render_index_html(
        _INDEX_TEMPLATE,
        brand=_brand(),
        seo_base_url=_seo_base(),
        locale="ru",
        indexable=True,
        path="products/documents",
    )
    assert f'<link rel="canonical" href="{_seo_base()}/products/documents"' in html
    assert f'hreflang="en" href="{_seo_base()}/en/products/documents"' in html
    assert f'hreflang="x-default" href="{_seo_base()}/products/documents"' in html


def test_render_index_html_en_and_noindex() -> None:
    en = render_index_html(
        _INDEX_TEMPLATE,
        brand=_brand(),
        seo_base_url=_seo_base(),
        locale="en",
        indexable=True,
        path="products/documents",
    )
    assert f'<link rel="canonical" href="{_seo_base()}/en/products/documents"' in en
    private = render_index_html(
        _INDEX_TEMPLATE,
        brand=_brand(),
        seo_base_url=_seo_base(),
        locale="ru",
        indexable=False,
        path="",
    )
    assert 'content="noindex,nofollow"' in private
    assert "hreflang" not in private


def test_snapshot_preserves_reciprocal_language_links_and_svg_titles() -> None:
    page = public_page_for_path("about")
    assert page is not None
    fragment = _SNAPSHOT_HTML.replace('<html lang="ru">', "").replace("</html>", "")
    fragment = fragment.replace("</head>", "<title>stale</title></head>").replace(
        "</body>", '<svg><title>Logo</title></svg><a href="/about">About</a></body>'
    )
    for locale in SEO_LOCALES:
        result = postprocess_snapshot(
            fragment, page=page, locale=locale, brand=_brand(), seo_base_url=_seo_base()
        )
        assert page_errors(result, _seo_base(), page.path, locale) == []
        assert "<svg><title>Logo</title></svg>" in result
        assert "<title>stale</title>" not in result
        assert result.endswith("</html>")
        if locale == "en":
            assert 'href="/en/about"' in result
            wrong_docs = result.replace("</body>", '<a href="/documentation/">Docs</a></body>')
            assert any("справку" in error for error in page_errors(wrong_docs, _seo_base(), page.path, locale))
        bad = result.replace("</body>", "<template shadowrootmode=\"open\">linnex-agent.dl_step4</template></body>")
        assert any("dl_step4" in error for error in page_errors(bad, _seo_base(), page.path, locale))


def test_static_and_rendered_product_previews_agree_with_sitemap() -> None:
    base = _seo_base()
    sitemap = build_marketing_sitemap_xml(base)
    assert "<lastmod>" not in sitemap
    for page in PUBLIC_PAGES:
        if page.kind not in {"product", "solution"}:
            continue
        for locale in SEO_LOCALES:
            expected = base + preview_path(page.path, locale)
            assert expected in sitemap
            shell = render_index_html(
                _SNAPSHOT_HTML, brand=_brand(), seo_base_url=base,
                locale=locale, indexable=True, path=page.path,
            )
            snapshot = postprocess_snapshot(
                shell, page=page, locale=locale, brand=_brand(), seo_base_url=base
            )
            for document in (shell, snapshot):
                assert f'property="og:image" content="{expected}"' in document
                assert f'name="twitter:image" content="{expected}"' in document


def test_indexnow_delta_includes_removed_pages_and_is_stable() -> None:
    previous = {"a": "1", "b": "1", "gone": "1"}
    current = {"a": "1", "b": "2", "new": "1"}
    assert changed_urls(previous, current) == ["b", "gone", "new"]
    assert changed_urls(current, current) == []


def test_router_seo_explains_own_key_and_free_routing_in_both_languages() -> None:
    for language in SEO_LOCALES:
        headline = "доступ к моделям ИИ со своим ключом API" if language == "ru" else "use AI models with your own API key"
        fee = "берёт 0 ₽" if language == "ru" else "charges no routing fee"
        html = render_index_html(
            _INDEX_TEMPLATE,
            brand=_brand(),
            seo_base_url=_seo_base(),
            locale=language,
            indexable=True,
            path="products/ai-router",
        )
        assert f"<title>AI Router — {headline}" in html
        assert fee in html.split('name="description" content="', 1)[1].split('"', 1)[0]
        assert f'hreflang="en" href="{_seo_base()}/en/products/ai-router"' in html


@pytest.mark.no_test_doubles
def test_memory_search_preview_and_structured_data_use_product_copy() -> None:
    page = public_page_for_path("products/memory")
    assert page is not None
    brand = _brand()
    base = _seo_base()
    for locale in SEO_LOCALES:
        bundle = Path(__file__).resolve().parents[2] / "core/i18n/translations" / locale / "frontend_products.json"
        product = json.loads(bundle.read_text(encoding="utf-8").replace("{platformName}", brand.platform_name))["memory"]
        shell = render_index_html(
            _SNAPSHOT_HTML, brand=brand, seo_base_url=base, locale=locale, indexable=True, path=page.path,
        )
        assert f"<title>{product['meta_title']}</title>" in shell
        assert f'property="og:image" content="{base}{preview_path(page.path, locale)}"' in shell
        graph = build_ld_graph(page, brand=brand, seo_base_url=base, locale=locale)
        assert graph is not None
        nodes = graph["@graph"]
        assert isinstance(nodes, list)
        by_type = {str(node["@type"]): node for node in nodes if isinstance(node, dict)}
        assert by_type["SoftwareApplication"]["name"] == f"{brand.platform_name} Memory"
        assert by_type["FAQPage"]["mainEntity"] == [
            {
                "@type": "Question", "name": product[f"faq{i}_q"],
                "acceptedAnswer": {"@type": "Answer", "text": product[f"faq{i}_a"]},
            }
            for i in range(1, 7)
        ]
