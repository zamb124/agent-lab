"""HTTP-тесты GET /frontend/api/platform/brand (multi-brand bootstrap)."""

from __future__ import annotations

import pytest
from httpx2 import AsyncClient

from core.identity.mcp_clients import PLUGIN_REPOSITORY
from core.types import parse_json_object, require_json_array, require_json_object

pytestmark = [pytest.mark.no_test_doubles, pytest.mark.no_service_client_patch, pytest.mark.asyncio]


BRAND = "/frontend/api/platform/brand"


@pytest.mark.parametrize(("host", "support"), [
    ("linnex.io", "info@linnex.io"),
    ("agents-lab.ru", "helpme@linnex.io"),
])
@pytest.mark.parametrize("origin", [None, "https://app.linnex.io"])
async def test_brand_bootstrap_cache_scope(
    frontend_client: AsyncClient, host: str, support: str, origin: str | None,
) -> None:
    headers = {"Host": host}
    if origin:
        headers["Origin"] = origin
    response = await frontend_client.get(BRAND, headers=headers)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, max-age=60, must-revalidate"
    assert [value.strip().lower() for value in response.headers["vary"].split(",")].count("origin") == 1
    assert response.headers.get("access-control-allow-origin") == origin
    assert "set-cookie" not in response.headers
    payload = parse_json_object(response.content)
    assert payload["base_domain"] == host
    assert payload["platform_name"] == "Linnex"
    assert payload["support_email"] == support
    assert payload["apex_origin"] == f"https://{host}/"
    assert host in require_json_array(payload["supported_domains"])
    assert payload["models_product_name"] == "Linnex Local Models"
    assert payload["voice_product_name"] == "Linnex Voice"
    assert payload["llms_display_label"] == "Linnex LLMs"
    assert payload["flows_product_label"] == "Linnex Flows"


@pytest.mark.parametrize(("host", "base"), [
    ("system.lvh.me:9004", "lvh.me"),
    ("localhost:9004", "localhost"),
])
async def test_platform_brand_dev_host(frontend_client: AsyncClient, host: str, base: str) -> None:
    response = await frontend_client.get(BRAND, headers={"Host": host})
    assert response.status_code == 200
    payload = parse_json_object(response.content)
    assert payload["base_domain"] == base
    assert payload["platform_name"] == "Linnex"
    assert payload["apex_origin"] == f"http://{host}/"


async def test_brand_cache_only_on_success(frontend_client: AsyncClient) -> None:
    preflight = await frontend_client.options(BRAND, headers={"Host": "linnex.io"})
    assert preflight.status_code == 200 and "cache-control" not in preflight.headers
    response = await frontend_client.get(BRAND, headers={"Host": "evil.example.com"})
    assert response.status_code == 400
    assert "max-age" not in response.headers.get("cache-control", "")


async def test_startup_card_linnex_branding(frontend_client: AsyncClient) -> None:
    response = await frontend_client.get(
        "/frontend/api/public/startup-card",
        headers={"Host": "linnex.io"},
    )
    assert response.status_code == 200
    card = parse_json_object(response.content)
    assert card["name"] == "Linnex"
    assert card["website_url"] == "https://linnex.io"


async def test_public_legal_linnex(frontend_client: AsyncClient) -> None:
    response = await frontend_client.get(
        "/frontend/api/public/legal",
        headers={"Host": "linnex.io"},
    )
    assert response.status_code == 200
    legal = parse_json_object(response.content)
    assert legal["company_name_ru"] == "ООО «ЛАЙНЕКС»"
    assert legal["company_name_en"] == 'OBSCHESTVO S OGRANICHENNOI OTVETSTVENNOSTYU "LAINEKS"'
    assert legal["inn"] == "9717194941"
    assert legal["kpp"] == "771701001"
    assert legal["ogrn"] == "1267700280132"
    assert legal["cloud_provider"] == "HOSTKEY"
    assert legal["contact_email"] == "info@linnex.io"
    assert legal["support_email"] == "info@linnex.io"
    assert legal["dpo_email"] == "info@linnex.io"
    assert legal["bank_bik"] == "044525974"
    assert legal["bank_account"] == "40702810010002289174"


async def test_public_legal_agents_lab(frontend_client: AsyncClient) -> None:
    response = await frontend_client.get(
        "/frontend/api/public/legal",
        headers={"Host": "agents-lab.ru"},
    )
    assert response.status_code == 200
    legal = parse_json_object(response.content)
    assert legal["company_name_ru"] == "ООО «ЛАЙНЕКС»"
    assert legal["inn"] == "9717194941"
    assert legal["kpp"] == "771701001"
    assert legal["cloud_provider"] == "HOSTKEY"
    assert legal["contact_email"] == "legal@linnex.io"
    assert legal["support_email"] == "helpme@linnex.io"
    assert legal["dpo_email"] == "dpo@linnex.io"


async def test_public_site_bundle_linnex(frontend_client: AsyncClient) -> None:
    response = await frontend_client.get(
        "/frontend/api/public/site-bundle",
        headers={"Host": "linnex.io"},
    )
    assert response.status_code == 200
    payload = parse_json_object(response.content)
    legal = require_json_object(payload["legal"])
    assert legal["company_name_ru"] == "ООО «ЛАЙНЕКС»"
    assert legal["inn"] == "9717194941"
    assert legal["kpp"] == "771701001"
    assert require_json_object(payload["marketing"])["telegram_community_url"] is None


@pytest.mark.parametrize("host,short_name", [
    ("linnex.io", "Linnex"),
    ("agents-lab.ru", "Linnex"),
])
async def test_pwa_manifest_host_aware(
    frontend_client: AsyncClient,
    host: str,
    short_name: str,
) -> None:
    path = "/manifest.json"
    response = await frontend_client.get(path, headers={"Host": host})
    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, max-age=60, must-revalidate"
    package = await frontend_client.get(path, params={"package": "io.linnex.app"}, headers={"Host": host})
    assert package.status_code == 200 and package.headers["cache-control"] == "no-cache, must-revalidate"
    payload = parse_json_object(response.content)
    assert payload["short_name"] == short_name
    name = payload["name"]
    assert isinstance(name, str) and short_name in name


@pytest.mark.parametrize(
    "host,platform_name",
    [
        ("linnex.io", "Linnex"),
        ("agents-lab.ru", "Linnex"),
    ],
)
async def test_llms_txt_host_aware(
    frontend_client: AsyncClient,
    host: str,
    platform_name: str,
) -> None:
    response = await frontend_client.get(
        "/llms.txt",
        headers={"Host": host},
    )
    assert response.status_code == 200
    body = response.text
    assert body.startswith(f"# {platform_name}\n")
    assert "## Pages" in body
    assert "products/agents" in body
    assert "documentation/llms.txt" in body
    assert "documentation/en/llms.txt" in body
    assert f"{platform_name} {platform_name} Desktop" not in body
    if host == "linnex.io":
        assert f"({PLUGIN_REPOSITORY}#readme)" in body
        assert f"({PLUGIN_REPOSITORY}/releases)" in body
    else:
        assert PLUGIN_REPOSITORY not in body


@pytest.mark.parametrize(
    "host,platform_name",
    [
        ("linnex.io", "Linnex"),
        ("agents-lab.ru", "Linnex"),
    ],
)
async def test_pwa_sw_and_offline_host_aware(
    frontend_client: AsyncClient,
    host: str,
    platform_name: str,
) -> None:
    sw_response = await frontend_client.get(
        "/sw.js",
        headers={"Host": host},
    )
    assert sw_response.status_code == 200
    assert "no-store" in sw_response.headers["cache-control"]
    assert platform_name.encode() in sw_response.content
    assert b"__PLATFORM_NAME__" not in sw_response.content

    offline_response = await frontend_client.get(
        "/offline.html",
        headers={"Host": host},
    )
    assert offline_response.status_code == 200
    assert f"Нет подключения - {platform_name}" in offline_response.text
