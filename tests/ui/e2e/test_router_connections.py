"""Публичная страница Router, ключи приложения и настройка провайдеров компании."""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlencode

import pytest
from fastapi import FastAPI
from httpx2 import AsyncClient
from openai import AuthenticationError, PermissionDeniedError
from playwright.async_api import Locator, Page, expect

from apps.frontend.di import FrontendDi
from core.ai.company_settings import CompanyAIProviders
from core.ai.llm_models_service import LLMModelsService
from core.ai.models import AIModelRecord
from core.ai.providers import AICapability
from core.ai.router_routes import RouterTarget
from core.billing.service import BillingService
from core.models.billing_resource_price import BillingResourcePrice
from core.models.identity_models import Company
from core.utils.time import utcnow
from scripts.testing.router_console import console_routes
from tests.fixtures.ai_provider_defaults import build_test_ai_providers
from tests.fixtures.auth import AccountCompany, Principal
from tests.fixtures.emulators import serve_http
from tests.fixtures.financial import post_test_movement
from tests.fixtures.router_gateway import openai_chat_deployment as openai_chat_deployment
from tests.fixtures.router_gateway import router_executable as router_executable
from tests.fixtures.services import LiveStack
from tests.fixtures.test_database_env import TEST_ROUTER_PROVIDER_PORT, router_identity_env
from tests.router.application import CONTROL, attach_chat_provider, check_project_receipt
from tests.router.client import node_catalog, running_router, sdk
from tests.router.provider_events import install_chat_provider
from tests.ui.e2e.flows_e2e_helpers import (
    flows_api_create_flow,
    flows_api_delete_flow,
    flows_chat_composer_value,
    flows_chat_type_composer,
    flows_chat_wait_ready,
    flows_doc_flow_id,
    flows_llm_payload,
)
from tests.ui.e2e.platform_menu import select_settings_section
from tests.ui.harness import AppUI, dismiss_cookie_banner, ui_set_platform_field
from tests.ui.ingress import ui_ingress
from tests.ui.personas import UiTestUser


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(120)
@pytest.mark.parametrize("choose_company", [False, True], ids=["direct", "picker"])
async def test_provider_link_from_apex(frontend_ui: AppUI, ui_page_system: Page, choose_company: bool) -> None:
    """Старые ссылки Desktop сохраняют раздел и фильтр в том числе при ручном выборе компании."""
    page = ui_page_system
    target = "/ai-router/providers?capability=llm_chat"
    if choose_company:
        picker = "/select-company?" + urlencode({"return_path": target})
        _ = await page.goto(frontend_ui.apex_origin + picker, wait_until="domcontentloaded")
        await page.locator("select-company-page .company-card.active").click(timeout=30_000)
    else:
        response = await page.goto(frontend_ui.apex_origin + target, wait_until="domcontentloaded")
        assert response and response.ok
        assert response.request.redirected_from and response.request.redirected_from.url == frontend_ui.apex_origin + target
    await expect(page).to_have_url(frontend_ui.origin + target, timeout=30_000)
    providers = page.locator("company-ai-providers[router-page]")
    await expect(providers.locator(".capability-card").first).to_be_visible(timeout=30_000)


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(120)
async def test_custom_provider_task_fields(frontend_ui: AppUI, ui_page_system: Page) -> None:
    page = ui_page_system
    await frontend_ui.open(page)
    _ = await page.goto(f"{frontend_ui.origin}/dashboard", wait_until="domcontentloaded")
    await expect(page.locator("platform-user button.user-button")).to_be_visible(timeout=30000)
    _ = await page.goto(f"{frontend_ui.origin}/settings", wait_until="domcontentloaded")
    settings = page.locator("frontend-settings-page")
    await expect(settings.locator(".info-grid")).to_be_visible(timeout=30000)
    await dismiss_cookie_banner(page, optional=True)
    await select_settings_section(settings, "AI-провайдеры")
    await expect(settings.locator(".task summary").first).to_be_visible(timeout=30000)
    await settings.get_by_text(re.compile("Подключить свой сервер|Connect custom server", re.I)).first.click()
    modal = page.locator("frontend-ai-custom-provider-modal")
    await expect(modal).to_be_visible(timeout=15000)
    switches = modal.locator(".caps-grid platform-switch button")
    await expect(switches).to_have_count(11)
    models = modal.locator(".form-row-2").last.locator("platform-field")
    await switches.first.click()
    await switches.last.click()
    await expect(models).to_have_count(2)
    await ui_set_platform_field(models.first, "chat-local")
    await ui_set_platform_field(models.last, "speech-local")
    await switches.first.click()
    await expect(models).to_have_count(1)
    await expect(models.first.locator("input:visible")).to_have_value("speech-local")
    await page.set_viewport_size({"width": 390, "height": 844})
    await switches.first.click()
    await expect(models).to_have_count(2)
    await expect(models.last.locator("input:visible")).to_have_value("chat-local")
    await expect(modal.locator("details summary")).to_be_visible()
    assert await modal.locator(".form-grid").evaluate("(el) => el.scrollWidth <= el.clientWidth + 1")


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(120)
async def test_company_provider_key_lifecycle(frontend_ui: AppUI, ui_page_system: Page, unique_id: str) -> None:
    page = ui_page_system
    await frontend_ui.open(page)
    _ = await page.goto(f"{frontend_ui.origin}/ai-router/providers", wait_until="domcontentloaded")
    await dismiss_cookie_banner(page, optional=True)
    providers = page.locator("company-ai-providers[router-page]")
    await providers.locator('provider-network [data-provider="openai"]').click(timeout=30_000)
    panel = providers.locator("company-provider-keys")
    add = panel.locator("platform-button[icon=plus]")
    if await add.count():
        await add.click()
    label = f"work-{unique_id}"
    await panel.locator(".form platform-field:first-child input:visible").fill(label)
    password = panel.locator("input[type=password]:visible")
    await password.fill("only-a-test-key-1234")
    await panel.locator("[data-save-key]").click()
    account = panel.locator(".account").filter(has_text=label)
    await expect(account).to_contain_text("1234")
    await expect(password).to_have_count(0)
    await expect(panel).not_to_contain_text("only-a-test-key")
    _ = await page.reload(wait_until="domcontentloaded")
    await providers.locator('provider-network [data-provider="openai"]').click(timeout=30_000)
    await expect(account).to_contain_text("1234")
    await account.locator(".actions platform-button").first.click()
    await password.fill("only-a-test-key-5678")
    await panel.locator("[data-save-key]").click()
    await expect(account).to_contain_text("5678")
    await expect(account).not_to_contain_text("1234")
    await account.locator("[data-remove-key]").click()
    await page.locator("platform-confirm-modal button.btn-danger").click()
    await expect(account).to_have_count(0)


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.catalog_writer
@pytest.mark.timeout(120)
async def test_openai_models_follow_task_in_company_settings(
    frontend_ui: AppUI, ui_page_system: Page, ui_user_system: UiTestUser, local_providers: LLMModelsService, tmp_path: Path,
) -> None:
    """Signed discovery, search, persistence and reload on desktop and mobile."""
    company_id = ui_user_system.company_id
    assert company_id is not None
    company = await Company.get(company_id)
    assert company is not None
    original = CompanyAIProviders.from_metadata(company.metadata).to_metadata_dict()
    rows = await local_providers.fetch_model_records_by_provider("openai")
    ids = [row.ai_model_id for row in rows]
    previous = await AIModelRecord.get_many(ids)
    page = ui_page_system
    try:
        _ = await AIModelRecord.sync_catalog(rows)
        await frontend_ui.open(page)
        for task, width in (("llm_chat", 1280), ("llm_summarize", 390), ("llm_format_markdown", 390)):
            await page.set_viewport_size({"width": width, "height": 844})
            _ = await page.goto(
                f"{frontend_ui.origin}/ai-router/providers?capability={task}&builtin=openai",
                wait_until="domcontentloaded",
            )
            await dismiss_cookie_banner(page, optional=True)
            card = page.locator("company-ai-providers[router-page] .capability-card")
            await expect(card).to_be_visible(timeout=30_000)
            editor = card.locator("platform-llm-config-editor")
            field = editor.locator('platform-field[type="enum"] input:visible').first
            save = card.locator(".actions > platform-button button:visible").last
            await expect(save).to_be_disabled()
            await field.scroll_into_view_if_needed()
            await field.click()
            options = page.locator("[data-enum-value]:visible")
            await expect(options.filter(has_text="gpt-4o-mini")).to_be_visible()
            await expect(options).to_have_count(2)
            values = [await item.get_attribute("data-enum-value") for item in await options.all()]
            assert sorted(value for value in values if value) == ["gpt-4.1", "gpt-4o-mini"]
            assert await page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            _ = await page.screenshot(path=tmp_path / f"openai-{task}-{width}.png", animations="disabled", scale="css")
            await field.fill("mini")
            await expect(options).to_have_count(1)
            await page.locator('[data-enum-value="gpt-4o-mini"]:visible').click()
            await expect(field).to_have_value("gpt-4o-mini")
            await expect(save).to_be_enabled()
            await save.click()
            await expect(editor).to_have_js_property("clearable", True)
            _ = await page.reload(wait_until="domcontentloaded")
            await expect(field).to_have_value("gpt-4o-mini", timeout=30_000)
            company = await Company.get(company_id)
            assert company is not None
            saved = CompanyAIProviders.from_metadata(company.metadata).get_capability_override(AICapability(task))
            assert saved and saved.provider == "openai" and saved.model == "gpt-4o-mini"
            assert not saved.connection_ref
    finally:
        company = await Company.get(company_id)
        assert company is not None
        await company.replace_ai_providers(original)
        _ = await AIModelRecord.objects.filter(ai_model_id__in=ids).delete()
        if previous:
            _ = await AIModelRecord.sync_catalog(list(previous.values()))


async def _key_form(page: Page) -> tuple[Locator, Locator]:
    modal = page.locator("frontend-create-api-key-modal")
    name = modal.locator(".key-terms platform-field[type=string]").first.locator("input:visible")
    await expect(name).to_be_visible()
    return modal, name


async def _open_key(page: Page, origin: str, mode: str, width: int, unique_id: str) -> tuple[Locator, str]:
    await page.set_viewport_size({"width": width, "height": 844})
    _ = await page.goto(f"{origin}/api-keys", wait_until="domcontentloaded")
    keys = page.locator("frontend-api-keys-page")
    await expect(keys.locator("platform-empty-state[icon=key], .records-table")).to_be_visible(timeout=30_000)
    await dismiss_cookie_banner(page, optional=True)
    await keys.locator("page-header platform-button[icon=plus] button").click()
    modal, name_input = await _key_form(page)
    name = f"router-{mode}-{unique_id}"
    await name_input.fill(name)
    await modal.locator("[data-field=mode] input:visible").click()
    await page.locator(f'[data-enum-value="{mode}"]:visible').click()
    return modal, name


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(90)
@pytest.mark.parametrize(("mode", "width"), [("byok", 390), ("managed", 1280)])
async def test_router_empty_catalog(
    frontend_ui: AppUI, ui_page_system: Page, unique_id: str, mode: str, width: int,
) -> None:
    page = ui_page_system
    modal, _ = await _open_key(page, frontend_ui.origin, mode, width, unique_id)
    await expect(modal.locator("[data-state=no-models]")).to_be_visible()
    await expect(modal.locator(".form-footer platform-button[variant=primary] button")).to_be_disabled()
    await expect(modal.locator("[data-field=limit]")).to_have_count(int(mode == "managed"))
    await modal.locator(".form-footer platform-button[variant=ghost]").click()
    confirm = page.locator("platform-confirm-modal .confirm-actions button")
    await confirm.last.click()
    await expect(modal).to_have_count(0)


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
@pytest.mark.usefixtures("openai_chat_deployment")
async def test_router_console_key_lifecycle(
    frontend_ui: AppUI, flows_shell: AppUI, frontend_client_http: AsyncClient, frontend_di: FrontendDi, unused_tcp_port: int,
    ui_authenticated_page_factory: Callable[[str], Awaitable[Page]], unique_id: str, live_stack: LiveStack,
    router_executable: Path,
) -> None:
    own, paid = console_routes(live_stack.manifest.controller_pid)
    tenant = own.company_id
    company = AccountCompany(company_id=tenant, name=tenant, email_domain="test.local", subdomain=tenant)
    owner = await company.provision(frontend_di, user_id=f"owner-{unique_id}", name="Owner", roles=["owner", "admin"])
    issuer = await company.provision(frontend_di, user_id=own.user_id, name="Router", roles=["admin"])
    page = await ui_authenticated_page_factory(issuer.token)
    member = await company.provision(frontend_di, user_id=f"dev-{unique_id}", name="Developer", roles=["developer"])
    chat = await ui_authenticated_page_factory(member.token)
    origin = f"http://{tenant}.lvh.me:{unused_tcp_port}"
    router = live_stack.http("router") + "/v1"
    sends: list[str] = []
    provider = FastAPI()
    install_chat_provider(provider, sends)

    async def reset_connections() -> None:
        # The test gateway routes to a fixed tenant for the lifetime of the stack.
        account = await Company.get(tenant)
        assert account is not None
        await account.replace_ai_providers(build_test_ai_providers().to_metadata_dict())

    async with (
        AsyncExitStack() as cleanup,
        serve_http(provider, TEST_ROUTER_PROVIDER_PORT),
        running_router(
            router_executable, live_stack.http("frontend") + CONTROL, identity=router_identity_env(),
        ) as (peer, _process),
        ui_ingress(
            port=unused_tcp_port, origins={origin}, frontend_port=frontend_ui.spec.port, flows_port=flows_shell.spec.port,
        ),
    ):
        await reset_connections()
        _ = cleanup.push_async_callback(reset_connections)
        previous = await BillingResourcePrice.catalog_for_company(tenant)
        _ = cleanup.push_async_callback(BillingResourcePrice.replace_catalog, tenant, previous)
        await attach_chat_provider(frontend_client_http, owner.headers, own, model=None)
        await attach_chat_provider(
            frontend_client_http, owner.headers, own.model_copy(update={"provider": "custom:current"}), model="original",
        )
        flow_id = flows_doc_flow_id("router", unique_id)
        payload = flows_llm_payload(flow_id, name="Router", prompt="Reply")
        payload["nodes"]["agent"]["llm"] = {"allow_model_selection": True}
        _ = await flows_api_create_flow(origin, owner.token, payload)
        try:
            await _connect_from_chat(chat, page, origin, flow_id, own)
        finally:
            await flows_api_delete_flow(origin, owner.token, flow_id)
        assert not sends
        _ = await post_test_movement(tenant, 10)
        await BillingResourcePrice.replace_catalog(tenant, {"llm": {"*": 0.001}})
        for target, mode, width in ((own, "byok", 390), (paid, "managed", 1280)):
            await _exercise_project(
                page, origin, router, peer, unique_id, owner, issuer, frontend_client_http, target, mode, width, sends,
            )
        assert sends == ["Bearer client-key", "Bearer provider-key"]


async def _connect_from_chat(chat: Page, admin: Page, origin: str, flow_id: str, target: RouterTarget) -> None:
    _ = await chat.goto(f"{origin}/flows/{flow_id}", wait_until="domcontentloaded")
    await flows_chat_wait_ready(chat)
    draft = f"Черновик {flow_id}"
    await flows_chat_type_composer(chat, draft)
    voice = chat.locator('flows-chat-page platform-price-chip[action="voice"]:visible')
    voice_button = voice.locator("button")
    await expect(voice_button).to_have_attribute("data-mode", re.compile("free|paid|external|included"))
    voice_state = await voice_button.get_attribute("data-mode")
    await voice_button.hover()
    await expect(voice.locator("article")).to_be_visible()
    for stage in ("stt", "tts", "vad"):
        await expect(voice.locator(f'[data-rate="{stage}"]')).to_be_visible()
    voice_rates = await voice.locator("[data-rate] b").all_text_contents()
    await chat.keyboard.press("Escape")
    await expect(voice_button).to_have_attribute("aria-expanded", "false")
    picker = chat.locator("flows-chat-page flow-ui-model-picker")
    trigger = picker.locator(".trigger")
    async with chat.expect_response(f"{origin}/frontend/api/billing/quotes") as opened_quotes:
        await trigger.click()
    quotes = await opened_quotes.value
    assert quotes.ok
    assert (await quotes.json())["company_id"] == target.company_id
    current = picker.locator('button[data-provider="custom:current"][data-model="original"]')
    # Opening the picker refreshes the catalog. Search before choosing so the
    # option stays in place even when the response arrives during interaction.
    search = picker.get_by_role("combobox")
    await search.fill("original")
    await expect(current).to_be_enabled()
    await expect(current.locator('[data-payment="byok"]')).to_be_visible()
    await current.click()
    await expect(trigger).to_have_attribute("aria-expanded", "false")
    await expect(trigger.locator(".current")).to_contain_text("original")
    await expect(trigger).to_have_attribute("data-route", "byok")
    price = chat.locator('flows-chat-page platform-price-chip[action="model"]:visible button')
    await expect(price).to_have_attribute("data-mode", "external")
    assert await voice_button.get_attribute("data-mode") == voice_state
    assert await voice.locator("[data-rate] b").all_text_contents() == voice_rates
    await trigger.click()
    await expect(current).to_have_attribute("aria-selected", "true")
    locked = picker.locator(".locked-row").filter(has=chat.locator('a[href$="?provider=lab"]'))
    await expect(locked.locator("button.option")).to_be_disabled()
    async with chat.context.expect_page() as opened:
        await locked.locator("a").click()
    connection = await opened.value
    await expect(connection).to_have_url(f"{origin}/ai-router/providers?provider=lab")
    await expect(connection.locator('platform-empty-state[icon="lock"]')).to_be_visible(timeout=15_000)
    await expect(connection.locator(".custom-provider-card")).to_have_count(0)
    _ = await admin.goto(connection.url, wait_until="domcontentloaded")
    card = admin.locator(".custom-provider-card")
    await card.locator("platform-button[variant=secondary]").click()
    editor = admin.locator("frontend-ai-custom-provider-modal")
    await ui_set_platform_field(editor.locator(".form-row-2").last.locator("platform-field"), target.provider_model)
    await editor.locator(".form-footer platform-button[variant=primary] button").click()
    await expect(editor).to_have_count(0, timeout=15_000)
    await expect(card).to_contain_text(target.provider_model)
    await connection.close()
    await chat.bring_to_front()
    if await trigger.get_attribute("aria-expanded") == "false":
        await trigger.click()
    await picker.get_by_role("combobox").click()
    await expect(picker.locator('button[data-provider="custom:lab"]')).to_be_enabled(timeout=15_000)
    await expect(current).to_have_attribute("aria-selected", "true")
    assert await flows_chat_composer_value(chat) == draft


async def _exercise_project(
    page: Page, origin: str, router: str, peer: str, unique_id: str, owner: Principal, issuer: Principal,
    http: AsyncClient, target: RouterTarget, mode: str, width: int, sends: list[str],
) -> None:
    before = len(sends)
    budgets = await BillingService.router_project_budgets(target.company_id, [target.project_id], at=utcnow())
    previous_requests = budgets[target.project_id].byok_admissions
    modal, name = await _open_key(page, origin, mode, width, unique_id)
    await modal.locator("[data-field=project] input:visible").click()
    await page.locator(f'[data-enum-value="{target.project_id}"]:visible').click()
    grant = modal.locator(f'button[data-model="{target.model_id}"][data-method="chat/completions"]')
    await grant.click()
    await expect(grant).to_have_attribute("aria-pressed", "true")
    if mode == "managed":
        await modal.locator("[data-field=limit] input:visible").fill("12,75")
    await modal.locator(".form-footer platform-button[variant=primary] button").click()
    keys = page.locator("frontend-api-keys-page")
    banner = keys.locator(".secret-banner")
    secret = await banner.locator(".secret code").inner_text(timeout=15_000)
    async with sdk(router, secret) as client:
        model, = (await client.models.list()).data
        assert model.id == target.model_id and model.to_dict()["allowed_methods"] == ["chat/completions"]
        assert await node_catalog(peer, secret) == [{"id": model.id, "allowed_methods": ["chat/completions"]}]
        assert len(sends) == before
        member = f"/frontend/api/team/members/{issuer.user_id}"
        removed = await http.patch(member, headers=owner.headers, json={"roles": ["developer"]})
        assert removed.status_code == 200
        try:
            with pytest.raises(PermissionDeniedError):
                _ = await client.chat.completions.create(model=model.id, messages=[{"role": "user", "content": "deny"}])
            assert len(sends) == before
        finally:
            restored = await http.patch(member, headers=owner.headers, json={"roles": ["admin"]})
            assert restored.status_code == 200
        response = await client.chat.completions.with_raw_response.create(
            model=model.id, messages=[{"role": "user", "content": "token-price"}],
        )
        request_id = response.headers["x-request-id"]
    assert len(sends) == before + 1
    # The real Frontend applies the FREE company plan to the token catalog.
    await check_project_receipt(http, issuer.headers, target, request_id, llm_multiplier=Decimal("1.5"))
    _ = await page.reload(wait_until="domcontentloaded")
    row = keys.locator("tbody tr:has([data-action=manage-key])").filter(has_text=name)
    await expect(row).to_be_visible(timeout=30_000)
    await expect(banner).to_have_count(0)
    _ = await page.goto(f"{origin}/ai-router/projects", wait_until="domcontentloaded")
    project = keys.locator(f'[data-project="{target.project_id}"]')
    await expect(project).to_be_visible(timeout=30_000)
    await project.locator("[data-action=activity]").click()
    activity = keys.locator(".activity")
    receipt = activity.locator("li").filter(has_text=request_id)
    await expect(receipt.locator('.receipt-state[data-state="settled"]')).to_be_visible(timeout=15_000)
    await expect(receipt).to_contain_text(target.model_id)
    await expect(activity.locator("[role=alert]")).to_have_count(0)
    await project.locator("[data-action=activity]").click()
    await expect(activity).to_have_count(0)
    await project.locator("[data-action=limits]").click()
    editor = page.locator("frontend-router-project-limits-modal")
    quota = editor.locator("[data-field=quota] input:visible")
    cap = editor.locator("[data-field=cap] input:visible")
    save = editor.locator(".form-footer platform-button[variant=primary]")
    await quota.fill("70")
    await cap.fill("15,99")
    await save.click()
    await expect(editor).to_have_count(0, timeout=15_000)
    quota_text = f"{70 - previous_requests - int(mode == 'byok')} / 70"
    await expect(project).to_contain_text(quota_text)
    await expect(project).to_contain_text(re.compile(r"15[,.]99"))
    await keys.locator('nav a[href="/ai-router/keys"]').click()
    await expect(row).to_be_visible()
    await row.locator("summary").click()
    await expect(row).to_contain_text(target.model_id)
    await expect(row).to_contain_text("chat/completions")
    if mode == "managed":
        await expect(row).to_contain_text(re.compile(r"12[,.]75"))
    await row.locator("[data-action=pause]").click()
    await expect(row.locator(".paused")).to_be_visible()
    async with sdk(peer, secret) as second:
        with pytest.raises(AuthenticationError):
            _ = await second.models.list()
        await row.locator("[data-action=resume]").click()
        await expect(row.locator("[data-action=pause]")).to_be_visible()
        assert [model.id for model in (await second.models.list()).data] == [target.model_id]
    await row.locator("[data-action=manage-key]").click()
    panel = keys.locator(".key-panel")
    await expect(panel.locator(".event").first).to_be_visible()
    await panel.locator("[data-rotation=hour]").click()
    await panel.locator("[data-action=confirm-rotation]").click()
    replacement = await banner.locator(".secret code").inner_text(timeout=15_000)
    assert replacement != secret
    async with sdk(peer, secret) as initial_client, sdk(router, replacement) as current:
        assert [model.id for model in (await initial_client.models.list()).data] == [target.model_id]
        assert [model.id for model in (await current.models.list()).data] == [target.model_id]
        await panel.locator("[data-rotation=finish]").click()
        await panel.locator("[data-action=confirm-rotation]").click()
        await expect(panel.locator("[data-rotation=hour]")).to_be_visible()
        with pytest.raises(AuthenticationError):
            _ = await initial_client.models.list()
        assert [model.id for model in (await current.models.list()).data] == [target.model_id]
    await row.locator("button.btn-danger").click()
    await page.locator("platform-confirm-modal .confirm-actions button").last.click()
    await expect(row).to_have_count(0, timeout=15_000)
    await keys.locator("[data-action=archive]").click()
    archived = keys.locator(".archive .key-panel").filter(has_text=name)
    await expect(archived).to_be_visible(timeout=15_000)
    await expect(archived.locator("[data-rotation], [data-action=resume], [data-action=copy-rules]")).to_have_count(0)
    await archived.locator("[data-action=archive-history]").click()
    await expect(archived.locator(".event")).to_have_count(6, timeout=15_000)
    await archived.locator("[data-action=key-activity]").click()
    await expect(receipt.locator('.receipt-state[data-state="settled"]')).to_be_visible(timeout=15_000)
    await expect(banner).to_have_count(0)
    async with sdk(peer, replacement) as client:
        with pytest.raises(AuthenticationError):
            _ = await client.models.list()
    assert len(sends) == before + 1
    _ = await page.reload(wait_until="domcontentloaded")
    await keys.locator('nav a[href="/ai-router/projects"]').click()
    await expect(project).to_contain_text(quota_text, timeout=30_000)
    await project.locator("[data-action=limits]").click()
    await expect(quota).to_have_value("70")
    await quota.fill("")
    await cap.fill("")
    await save.click()
    await expect(editor).to_have_count(0, timeout=15_000)
    await expect(project).not_to_contain_text(quota_text)
    await expect(project).not_to_contain_text(re.compile(r"15[,.]99"))


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(90)
async def test_router_public_access(frontend_ui: AppUI, ui_page_anonymous: Page) -> None:
    page = ui_page_anonymous
    await page.set_viewport_size({"width": 390, "height": 844})
    _ = await page.goto(f"{frontend_ui.origin}/products/ai-router", wait_until="domcontentloaded")
    product = page.locator("product-ai-router-page")
    await expect(product.locator(".intro h1")).to_be_visible(timeout=30_000)
    await dismiss_cookie_banner(page, optional=True)
    payer = product.locator(".intro .switch platform-button")
    await expect(payer.first).to_have_attribute("aria-pressed", "true")
    await expect(product.locator(".explain")).to_contain_text("0")
    await payer.last.click()
    await expect(product.locator(".explain")).to_contain_text("Managed")
    await payer.first.click()
    for index, cached, price in ((0, 0, "10"), (1, 10, "6.25"), (2, 16, "4")):
        await product.locator(".cache .switch platform-button").nth(index).click()
        await expect(product.locator(".segments .read")).to_have_count(cached)
        amount = await product.locator(".price strong").inner_text()
        assert float(re.sub(r"[^0-9.,]", "", amount).replace(",", ".")) == float(price)
    assert await product.evaluate("(el) => el.scrollWidth <= window.innerWidth + 1")
    await product.locator(".open-console").click()
    login = page.locator("auth-modal")
    await expect(login).to_be_visible()
    await expect(login).to_have_js_property("returnPath", "/ai-router")


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(90)
async def test_router_workspace(frontend_ui: AppUI, ui_page_system: Page) -> None:
    page = ui_page_system
    await frontend_ui.open(page)
    _ = await page.goto(f"{frontend_ui.origin}/products/ai-router", wait_until="domcontentloaded")
    entry = page.locator("product-ai-router-page .open-console")
    await expect(entry).to_be_visible(timeout=30_000)
    await dismiss_cookie_banner(page, optional=True)
    await entry.click()
    screen = page.locator("frontend-api-keys-page[section=ai-router]")
    await expect(screen).to_be_visible(timeout=30_000)
    await screen.locator('nav a[href="/ai-router/catalog"]').click()
    catalog = page.locator("frontend-api-keys-page[section=ai-router-catalog]")
    await expect(catalog.locator(".catalog")).to_be_visible()
    await catalog.locator('nav a[href="/ai-router/keys"]').click()
    modes = page.locator("frontend-api-keys-page[section=ai-router-keys] .key-modes")
    await expect(modes.locator("article")).to_have_count(2)
    await expect(modes.locator("a[href='/billing']")).to_be_visible()
    for mode in ("byok", "managed"):
        await modes.locator(f'[data-mode="{mode}"] button').click()
        modal, _ = await _key_form(page)
        await expect(modal.locator("[data-field=mode]")).to_have_count(0)
        await expect(modal.locator("[data-field=limit]")).to_have_count(int(mode == "managed"))
        await modal.locator(".form-footer platform-button[variant=ghost]").click()
        await expect(modal).to_have_count(0)
    await modes.locator("a[href='/ai-router/providers']").click()
    providers = page.locator("company-ai-providers[router-page]")
    await expect(providers.locator(".task summary").first).to_be_visible(timeout=30_000)
    await expect(page).to_have_url(re.compile(r"/ai-router/providers$"))
    _ = await page.reload()
    await expect(providers.locator(".task summary").first).to_be_visible(timeout=30_000)
    await providers.locator('a[href="/ai-router"]').click()
    await expect(screen).to_be_visible(timeout=30_000)
    _ = await page.go_back()
    await expect(providers).to_be_visible(timeout=30_000)
    _ = await page.goto(f"{frontend_ui.origin}/ai-router/providers?capability=llm_chat", wait_until="domcontentloaded")
    task = providers.locator(".focused-task")
    await expect(task.locator(".capability-card")).to_be_visible(timeout=30_000)
    await expect(providers.locator(".capability-card")).to_have_count(1)
    await task.locator(".header > platform-button").first.click()
    custom = page.locator("frontend-ai-custom-provider-modal")
    await expect(custom).to_be_visible()
    await expect(custom).to_have_js_property("_capabilities", ["llm_chat"])
    await expect(custom.locator(".caps-grid platform-switch[checked]")).to_have_count(1)
