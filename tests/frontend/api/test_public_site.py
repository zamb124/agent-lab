"""HTTP-тесты публичного site-bundle, блога и карточки для каталогов."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import FastAPI
from httpx2 import ASGITransport, AsyncClient, Request

from apps.frontend.config import get_frontend_settings
from apps.frontend.seo.pages import PUBLIC_PRODUCT_KEYS
from core.api.companies import CompanyMembershipResponse
from core.identity.mcp_clients import EDITORS, RESOURCE_PATH
from core.types import parse_json_object, require_json_array


@pytest.mark.asyncio
async def test_public_site_bundle_contains_legal_and_marketing(frontend_client: AsyncClient) -> None:
    """GET site-bundle отдаёт legal и marketing из конфигурации."""
    response = await frontend_client.get("/frontend/api/public/site-bundle")
    assert response.status_code == 200
    payload = parse_json_object(response.text)
    assert isinstance(payload["legal"], dict)
    assert payload["legal"]["company_name_ru"]
    assert isinstance(payload["marketing"], dict)
    assert set(payload["marketing"]) == {"telegram_community_url", "yandex_metrika_id"}
    assert payload["analytics_configured"] is bool(payload["marketing"]["yandex_metrika_id"])
    assert isinstance(payload["cookie_consent_text_version"], str)
    assert payload["cookie_consent_text_version"]
    assert isinstance(payload["analytics_configured"], bool)


@pytest.mark.asyncio
async def test_public_blog_list_returns_items(frontend_client: AsyncClient) -> None:
    """Список материалов блога — непустой items[]."""
    response = await frontend_client.get("/frontend/api/public/blog")
    assert response.status_code == 200
    body = parse_json_object(response.text)
    items = body["items"]
    assert isinstance(items, list)
    assert len(items) >= 1
    first = items[0]
    assert isinstance(first, dict)
    assert isinstance(first["slug"], str)
    assert first["slug"]
    assert isinstance(first["title_ru"], str)


@pytest.mark.asyncio
async def test_public_blog_post_found_and_missing(frontend_client: AsyncClient) -> None:
    """Пост по slug и 404 для неизвестного slug."""
    ok = await frontend_client.get(
        "/frontend/api/public/blog/post",
        params={"slug": "ai-agent-memory"},
    )
    assert ok.status_code == 200
    data = parse_json_object(ok.text)
    assert data["slug"] == "ai-agent-memory"
    assert "body_ru" in data

    missing = await frontend_client.get(
        "/frontend/api/public/blog/post",
        params={"slug": "no-such-post-slug-xyz"},
    )
    assert missing.status_code == 404


@pytest.mark.asyncio
async def test_public_blog_post_linnex_brand_in_body(frontend_client: AsyncClient) -> None:
    """Текст блога подставляет platform_name для linnex.io."""
    response = await frontend_client.get(
        "/frontend/api/public/blog/post",
        params={"slug": "ai-agent-memory"},
        headers={"Host": "linnex.io"},
    )
    assert response.status_code == 200
    data = parse_json_object(response.text)
    body_en = data["body_en"]
    assert isinstance(body_en, str)
    assert "Linnex" in body_en
    assert "Humanitec" not in body_en


@pytest.mark.asyncio
async def test_public_startup_card_contract(frontend_client: AsyncClient) -> None:
    """Карточка продукта для внешних каталогов имеет ожидаемые поля."""
    response = await frontend_client.get("/frontend/api/public/startup-card")
    assert response.status_code == 200
    card = parse_json_object(response.text)
    assert card["name"] == "Linnex"
    assert isinstance(card["tagline_ru"], str)
    assert isinstance(card["products"], list)
    # Список продуктов деривится из реестра PUBLIC_PAGES (kind=product).
    assert len(card["products"]) == len(PUBLIC_PRODUCT_KEYS)
    assert all(isinstance(name, str) and name for name in card["products"])
    assert isinstance(card["deployment_modes"], list)


@pytest.mark.asyncio
async def test_sitemap_index_links_all_maps(frontend_client: AsyncClient) -> None:
    """Корневой /sitemap.xml — sitemapindex со ссылками на маркетинг, блог и docs."""
    response = await frontend_client.get("/sitemap.xml")
    assert response.status_code == 200
    text = response.text
    assert "<sitemapindex" in text
    for loc in (
        "/sitemap-marketing.xml",
        "/sitemap-blog.xml",
        "/documentation/sitemap.xml",
        "/documentation/en/sitemap.xml",
    ):
        assert loc in text


@pytest.mark.asyncio
async def test_sitemap_marketing_contains_image_namespace_and_preview_urls(frontend_client: AsyncClient) -> None:
    """Маркетинговая sitemap: image extension, hreflang и полный список публичных путей."""
    response = await frontend_client.get("/sitemap-marketing.xml")
    assert response.status_code == 200
    text = response.text
    assert 'xmlns:image="http://www.google.com/schemas/sitemap-image/1.1"' in text
    assert 'xmlns:xhtml="http://www.w3.org/1999/xhtml"' in text
    assert "<image:loc>" in text
    assert "/static/frontend/assets/images/main_img.png" in text
    for path in (
        "/cookies",
        "/consent/cookies",
        "/products/geo",
        "/products/wiki",
        "/products/ai-router",
        "/products/memory",
        "/products/shop",
        "/solutions/restaurant",
        "/solutions/coffee-shop",
        "/solutions/flowers",
        "/solutions/lawyer",
        "/products/worktracker",
        "/products/stock",
        "/policy",
        "/terms",
    ):
        assert path in text
    assert 'hreflang="ru"' in text
    assert 'hreflang="en"' in text
    assert 'hreflang="x-default"' in text
    assert "/en/products/agents" in text


@pytest.mark.asyncio
async def test_restaurant_redirect_preserves_locale_and_attribution(frontend_client: AsyncClient) -> None:
    for prefix in ("", "/en"):
        response = await frontend_client.get(
            f"{prefix}/products/restaurant?utm_source=menu&utm_campaign=qr",
            follow_redirects=False,
        )
        assert response.status_code == 301
        assert response.headers["location"] == f"{prefix}/solutions/restaurant?utm_source=menu&utm_campaign=qr"


@pytest.mark.asyncio
async def test_products_rag_redirects_to_documents_permanently(frontend_client: AsyncClient) -> None:
    """RAG выведен из витрины: продуктовая страница навсегда переехала
    на Документы — 301 и для ru, и для en-префикса."""
    for path, expected in (
        ("/products/rag", "/products/documents"),
        ("/en/products/rag", "/en/products/documents"),
    ):
        response = await frontend_client.get(path, follow_redirects=False)
        assert response.status_code == 301
        assert response.headers["location"].endswith(expected)


@pytest.mark.asyncio
async def test_pwastat_only_verifies_the_configured_apex(
    frontend_client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = get_frontend_settings()
    host = settings.primary_platform_domain
    brand = settings.platform_brands[host]
    proof = "12345678-1234-4321-8123-123456789abc"
    monkeypatch.setattr(brand, "pwastat_verification", proof)
    path = "/pwastat.txt"
    headers = {"Host": host}
    response = await frontend_client.get(path, headers=headers)
    assert response.status_code == 200
    assert response.content == proof.encode()
    assert response.headers["content-type"].startswith("text/plain")
    assert response.headers["x-robots-tag"] == "noindex"
    head = await frontend_client.head(path, headers=headers)
    assert head.status_code == 200 and not head.content
    tenant = await frontend_client.get(path, headers={"Host": f"company.{host}"})
    assert tenant.status_code == 404
    monkeypatch.setattr(brand, "pwastat_verification", None)
    assert (await frontend_client.get(path, headers=headers)).status_code == 404


@pytest.mark.asyncio
async def test_robots_txt_allows_ai_crawlers_and_disallows_private(frontend_client: AsyncClient) -> None:
    """robots.txt: AI-ботам разрешена индексация, приватные маршруты закрыты."""
    response = await frontend_client.get("/robots.txt")
    assert response.status_code == 200
    text = response.text
    for agent in ("GPTBot", "ClaudeBot", "PerplexityBot", "Google-Extended", "Applebot-Extended"):
        assert f"User-agent: {agent}" in text
    for disallowed in ("/settings", "/dashboard", "/login", "/billing", "/l/", "/documents/"):
        assert f"Disallow: {disallowed}" in text
    assert "Sitemap:" in text
    assert "/sitemap.xml" in text


@pytest.mark.asyncio
async def test_llms_txt_links_documentation_llms(frontend_client: AsyncClient) -> None:
    """Корневой llms.txt ссылается на llms.txt и llms-full.txt документации."""
    response = await frontend_client.get("/llms.txt")
    assert response.status_code == 200
    text = response.text
    assert "/documentation/llms.txt" in text
    assert "/documentation/llms-full.txt" in text
    assert "/documentation/en/llms.txt" in text


@pytest.mark.asyncio
async def test_spa_private_route_served_with_noindex_header(frontend_client: AsyncClient) -> None:
    """Неиндексируемый анонимный маршрут (login) отдаётся с X-Robots-Tag: noindex."""
    response = await frontend_client.get("/login", headers={"Accept": "text/html"})
    assert response.status_code == 200
    assert "noindex" in (response.headers.get("x-robots-tag") or "")


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/login", "/dashboard"])
async def test_native_launch_keeps_web_release(frontend_client: AsyncClient, path: str, auth_token: str) -> None:
    if path == "/dashboard":
        frontend_client.cookies.set("auth_token", auth_token)
        # The apex sends users to the company picker. Test the actual dashboard on its tenant host.
        memberships = await frontend_client.get("/frontend/api/companies/me")
        assert memberships.status_code == 200
        items = require_json_array(parse_json_object(memberships.content)["items"], "companies")
        companies = [CompanyMembershipResponse.model_validate(item) for item in items]
        active = next(item for item in companies if item.is_active)
        path = f"http://{active.subdomain}.linnex.io/dashboard"
    headers = {"Accept": "text/html", "User-Agent": "Linnex/1 LinnexProduct/agents"}
    native = await frontend_client.get(path, headers=headers)
    browser = await frontend_client.get(path, headers={"Accept": "text/html"})
    assert native.status_code == browser.status_code == 200
    assert not native.history and not browser.history
    assert "user-agent" in native.headers["vary"].lower()
    assert "user-agent" in browser.headers["vary"].lower()
    entry = 'src="/static/frontend/index.js'
    launch = 'src="/static/frontend/launch.js'
    assert browser.text.count(entry) == native.text.count(launch) == 1
    assert native.text.split(launch)[1].split('"')[0] == browser.text.split(entry)[1].split('"')[0]


@pytest.mark.asyncio
async def test_sitemap_blog_survives_malformed_index(
    frontend_client: AsyncClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Битый blog index.json → пустая urlset (200), не 500; событие blog_index_invalid."""
    blog_dir = tmp_path / "blog"
    blog_dir.mkdir()
    _ = (blog_dir / "index.json").write_text("not json at all", encoding="utf-8")
    monkeypatch.setattr(get_frontend_settings(), "seo_dist_dir", tmp_path)
    response = await frontend_client.get("/sitemap-blog.xml")
    assert response.status_code == 200
    assert "<urlset" in response.text
    assert "<url>" not in response.text


@pytest.mark.asyncio
async def test_public_blog_api_survives_malformed_index(
    frontend_client: AsyncClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Битый index.json → пустой список (200), не 500: один битый артефакт
    не роняет публичный блог-API."""
    blog_dir = tmp_path / "blog"
    blog_dir.mkdir()
    _ = (blog_dir / "index.json").write_text("not json at all", encoding="utf-8")
    monkeypatch.setattr(get_frontend_settings(), "seo_dist_dir", tmp_path)
    response = await frontend_client.get("/frontend/api/public/blog")
    assert response.status_code == 200
    assert parse_json_object(response.text)["items"] == []


@pytest.mark.asyncio
async def test_blog_slug_traversal_falls_back_to_noindex_spa(frontend_client: AsyncClient) -> None:
    """Slug с точками/слэшами/верхним регистром не попадает в Path-join: SPA noindex."""
    for path in ("/blog/x..y", "/blog/A-B", "/blog/slug.html"):
        response = await frontend_client.get(path)
        assert response.status_code == 200, path
        assert "<frontend-app" in response.text, path
        assert "noindex" in (response.headers.get("x-robots-tag") or ""), path


@pytest.mark.asyncio
async def test_public_page_redirect_normalizes_locale_slash_and_query(frontend_client: AsyncClient) -> None:
    for path, target in (("/en/", "/en"), ("/products/wiki/", "/products/wiki"), ("/en/products/rag/", "/en/products/documents")):
        response = await frontend_client.get(path + "?utm_term=a%20b", follow_redirects=False)
        assert response.status_code == 301
        assert response.headers["location"] == target + "?utm_term=a%20b"

@pytest.mark.asyncio
@pytest.mark.parametrize("name", list(EDITORS))
@pytest.mark.parametrize("origin", ["https://linnex.io", "https://system.localhost"])
async def test_install_registered_mcp_editor(frontend_app: FastAPI, name: str, origin: str) -> None:
    # Inspect the response before HTTP redirect resolution. VS Code uses an opaque URI.
    request = Request("GET", origin + "/frontend/api/public/mcp/install", params={"editor": name})
    async with ASGITransport(app=frontend_app) as transport:
        response = await transport.handle_async_request(request)
        await response.aclose()
    assert response.status_code == 303
    assert response.headers["location"] == EDITORS[name].link(origin + RESOURCE_PATH)
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.asyncio
async def test_mcp_editor_must_be_registered(frontend_client: AsyncClient) -> None:
    response = await frontend_client.get(
        "/frontend/api/public/mcp/install", params={"editor": "unknown"}, follow_redirects=False,
    )
    assert 400 <= response.status_code < 500
    assert "location" not in response.headers
