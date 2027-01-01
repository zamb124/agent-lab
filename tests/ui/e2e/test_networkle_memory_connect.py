"""Create a real memory bank, select it and inspect the scoped connection commands."""

from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.async_api import Locator, Page, expect

from tests.networkle.memory_test_helpers import memory_json_items
from tests.ui.e2e.memory_connection_helpers import inspect_memory_examples
from tests.ui.e2e.networkle_activity_tasks_helpers import (
    NETWORKLE_API_PREFIX,
    _networkle_client,
    networkle_api_create_entity,
)
from tests.ui.e2e.ui_gallery import OUT
from tests.ui.harness import AppUI, ui_form_submit, ui_set_platform_field


async def _search_allowance(scope: Locator) -> tuple[Locator, int]:
    meters = scope.locator("networkle-memory-allowance [role=meter]")
    await expect(meters).to_have_count(3, timeout=30_000)
    value = await meters.first.get_attribute("aria-valuenow")
    assert value is not None
    return meters.first, int(value)


@pytest.mark.no_test_doubles
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180, func_only=True)
async def test_networkle_memory_connect(
    networkle_ui: AppUI, ui_page_system: Page, unique_id: str, auth_token_system: str,
) -> None:
    page = ui_page_system
    bank = f"connect-{unique_id[:8]}"
    await networkle_ui.open(page)
    await page.set_viewport_size({"width": 1440, "height": 1024})
    _ = await page.goto(f"{networkle_ui.origin}/networkle/namespaces?create=memory", wait_until="domcontentloaded")
    modal = page.locator("networkle-namespace-modal")
    await expect(modal).to_be_visible(timeout=30_000)
    await expect(page).to_have_url(f"{networkle_ui.origin}/networkle/namespaces")
    name = modal.locator("platform-field").first
    await ui_set_platform_field(name, "invalid bank")
    await ui_form_submit(modal).click()
    await expect(name.get_by_role("alert")).to_contain_text("64")
    await ui_set_platform_field(name, bank)
    await ui_form_submit(modal).click()
    ready = modal.locator("networkle-memory-connect")
    await expect(ready).to_be_visible(timeout=30_000)
    await ready.locator('[data-protocol="api"]').click()
    await expect(ready.locator("code")).to_contain_text(f'"namespace":"{bank}"')
    await ready.locator('[data-protocol="test"]').click()
    await expect(ready.locator(".probe-button button")).to_be_disabled()
    await ready.locator(".probe-input input").fill("Витрины")
    await ready.locator(".probe-button").click()
    await expect(ready.locator(".probe-empty")).to_be_visible(timeout=20_000)
    await modal.locator(".form-footer platform-button").click()
    await expect(modal).to_be_hidden(timeout=30_000)
    sidebar = page.locator("networkle-sidebar")
    await expect(sidebar).to_be_visible(timeout=60_000)
    section = sidebar.locator(".nav-section").filter(has=page.locator(".memory-access"))
    await expect(section.locator("button.nav-item").first).to_be_visible()
    await expect(section.locator(".nav-title")).to_be_visible()
    await expect(section.locator("button.nav-item.active")).to_contain_text(bank)
    await section.locator(".memory-access summary").click()
    await expect(section.locator(".memory-access p > code")).to_have_text(bank)
    connect = section.locator("networkle-memory-connect")
    await expect(connect.locator("code")).to_contain_text("/mcp")
    await expect(connect.locator(".editors a").first).to_be_visible()
    await connect.locator('[data-protocol="api"]').click()
    command = connect.locator("code")
    await expect(command).to_contain_text("/networkle/api/v1/memory/recall")
    await expect(command).to_contain_text(f'"namespace":"{bank}"')
    await expect(command).to_contain_text('"read_scope":"bank"')
    await expect(command).to_contain_text("PLATFORM_TOKEN")
    searches, before = await _search_allowance(section)
    entity_id = await networkle_api_create_entity(
        networkle_ui.origin, auth_token_system, namespace=bank, entity_type="fact", attributes={"kind": "world"},
        name="Отгрузка витрин", description="Согласована отгрузка витрин на 19 марта.",
    )
    await connect.locator('[data-protocol="test"]').click()
    field = connect.locator(".probe-input input")
    await field.fill("Отгрузка витрин")
    await field.press("Enter")
    item = connect.locator(".probe-item").filter(has_text="Отгрузка витрин").first
    await expect(item).to_be_visible(timeout=20_000)
    await expect(item.locator(".probe-channel").first).to_be_visible()
    await expect(searches).to_have_attribute("aria-valuenow", str(before + 1), timeout=20_000)
    reuse = connect.locator("details.reuse")
    curl, payload = await inspect_memory_examples(reuse, "recall")
    assert payload == {
        "namespace": bank, "query": "Отгрузка витрин", "read_scope": "bank", "include_source": True,
    }
    await reuse.locator('[data-copy="api"]').click()
    await expect(reuse.get_by_role("status").first).to_have_text("Скопировано")
    # Chromium exposes the read API on localhost, the HTTP subdomain uses native copy.
    if await page.evaluate("window.isSecureContext"):
        assert await page.evaluate("navigator.clipboard.readText()") == curl
    await expect(searches).to_have_attribute("aria-valuenow", str(before + 1))
    # Replay only the local API path with the same worker/company as the browser.
    async with _networkle_client(networkle_ui.origin, auth_token_system) as client:
        response = await client.post(f"{NETWORKLE_API_PREFIX}/memory/recall", json=payload)
    assert response.status_code == 200, response.text
    assert any(record["entity_id"] == entity_id for record in memory_json_items(response))
    await field.fill("Другой вопрос")
    await expect(reuse).to_have_count(0)
    await expect(connect.locator(".probe-item")).to_have_count(0)


@pytest.mark.no_test_doubles
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180, func_only=True)
async def test_memory_key_form(frontend_ui: AppUI, ui_page_system: Page) -> None:
    page = ui_page_system
    await frontend_ui.open(page)
    _ = await page.goto(
        f"{frontend_ui.origin}/api-keys?create=memory&scopes=networkle:write", wait_until="domcontentloaded",
    )
    modal = page.locator("frontend-create-api-key-modal")
    await expect(modal).to_be_visible(timeout=30_000)
    assert parse_qs(urlsplit(page.url).query) == {"scopes": ["networkle:write"]}
    await expect(modal.locator("platform-field").first).to_have_js_property("value", "Memory")
    selected = modal.get_by_role("switch", checked=True)
    await expect(selected).to_have_count(1)
    await expect(selected).to_have_accessible_name("NetWorkle: чтение")
    await expect(page.locator(".secret-banner")).to_have_count(0)
    _ = await page.reload(wait_until="domcontentloaded")
    await expect(page.locator("frontend-api-keys-page")).to_be_visible(timeout=30_000)
    await expect(modal).to_have_count(0)


@pytest.mark.no_test_doubles
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180, func_only=True)
async def test_standalone_memory_catalog(
    networkle_ui: AppUI, ui_page_system: Page, labor_law_revision: int,
) -> None:
    """A ready publication can be searched without creating an agent or a bank."""
    page = ui_page_system
    await networkle_ui.open(page)
    await page.set_viewport_size({"width": 1440, "height": 1024})
    await page.locator("networkle-sidebar [data-memory-library]").click()
    await expect(page).to_have_url(f"{networkle_ui.origin}/networkle/memory")
    _ = await page.reload(wait_until="domcontentloaded")
    library = page.locator("networkle-memory-page networkle-memory-catalog")
    await expect(library).to_be_visible(timeout=30_000)
    search = library.locator("input").first
    await search.fill("нет такого банка")
    await expect(library.locator("[data-reset]")).to_be_visible(timeout=30_000)
    await expect(library.locator("article")).to_have_count(0)
    await library.locator("[data-reset]").click()
    await expect(search).to_have_value("")
    await library.get_by_role("button", name="Публичные", exact=True).click()
    await search.fill("ЗАРАБОТОК")
    bank = library.locator('article[data-address="publication:ru-law"]')
    await expect(bank).to_contain_text("Трудовое право РФ")
    await expect(bank).to_contain_text("Только чтение")
    await expect(library.locator("[data-bank-add]")).to_have_count(0)
    await expect(library.locator("networkle-memory-connect")).to_have_count(0)
    searches, before = await _search_allowance(library)
    await bank.locator("[data-bank-connect]").click()
    await expect(library.locator("networkle-memory-connect")).to_have_count(1)
    probe = bank.locator("networkle-memory-probe")
    await probe.locator("input").fill("средний заработок")
    await probe.locator(".probe-button").click()
    result = probe.locator(".probe-item").filter(has_text="№ 540")
    await expect(result.locator("a")).to_have_attribute(
        "href", "http://publication.pravo.gov.ru/document/0001202504250031", timeout=30_000,
    )
    await expect(searches).to_have_attribute("aria-valuenow", str(before + 1), timeout=20_000)
    await result.scroll_into_view_if_needed()
    await page.screenshot(path=OUT / "networkle" / "memory-catalog.png")
    curl, args = await inspect_memory_examples(probe.locator("details.reuse"), "read")
    assert args == {"publication_id": "ru-law", "revision": labor_law_revision, "query": "средний заработок"}
    await page.set_viewport_size({"width": 390, "height": 844})
    await expect(probe.locator("details.reuse")).to_be_visible()
    assert await library.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
    await probe.locator("details.reuse summary").scroll_into_view_if_needed()
    await page.screenshot(path=OUT / "networkle" / "memory-connect-mobile.png")
    await bank.locator('[data-protocol="api"]').click()
    await expect(bank.locator("networkle-memory-code code")).to_have_text(curl)
    await bank.locator('[data-protocol="mcp"]').click()
    await expect(bank.locator("networkle-memory-code code")).to_contain_text("/mcp")
    await bank.locator('[data-protocol="test"]').click()
    await expect(probe.locator("input")).to_have_value("средний заработок")
    await expect(result).to_be_visible()
    await search.fill("ru-civil-2")
    await expect(library.locator("networkle-memory-connect")).to_have_count(0)
    await expect(library.locator(".probe-item")).to_have_count(0)
    await expect(searches).to_have_attribute("aria-valuenow", str(before + 1))
    _ = await page.goto(f"{networkle_ui.origin}/networkle/namespaces", wait_until="domcontentloaded")
    await page.locator('networkle-namespaces-page page-header platform-button[icon="book-open"]').click()
    await expect(library).to_be_visible(timeout=30_000)
    await expect(library.locator(".probe-item")).to_have_count(0)
