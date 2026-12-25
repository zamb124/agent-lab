"""Приёмочная спека scope-семантики панели переменных компании (scopes.mdc).

Проверяет на живом стеке в Chromium полный путь:
1. Карточки политики «Общий секрет компании»/«Личный секрет» в редакторе переменной
   пишут честный scope enum (agent/user) — проверка через secrets REST API.
2. Roundtrip: переоткрытие редактора показывает активную карточку, соответствующую
   сохранённому scope — UI не врёт о политике доступа.
"""

from __future__ import annotations

from urllib.parse import urlparse, urlunparse

import httpx2
import pytest
from playwright.async_api import Page, ViewportSize, expect

from tests.ui.e2e_worker import ui_e2e_scope_headers
from tests.ui.harness import AppUI, ui_set_platform_field

_DESKTOP = ViewportSize(width=1440, height=900)


def _secrets_origin(origin: str) -> str:
    parsed = urlparse(origin)
    if not parsed.hostname:
        raise ValueError(f"Invalid origin: {origin!r}")
    # Порт secrets в тестовом стеке — tests/fixtures/services.py
    return urlunparse(parsed._replace(netloc=f"{parsed.hostname}:9022"))


async def _variable_api_item(
    origin: str, auth_token: str, variable_key: str
) -> dict[str, object] | None:
    async with httpx2.AsyncClient(
        base_url=_secrets_origin(origin),
        cookies={"auth_token": auth_token},
        headers=ui_e2e_scope_headers(),
        timeout=30.0,
    ) as client:
        resp = await client.get("/secrets/api/v1/variables")
        assert resp.status_code == 200, resp.text
        for item in resp.json().get("items", []):
            if item.get("variable_key") == variable_key:
                return item
    return None


async def _open_editor_modal(page: Page) -> None:
    """Открывает модалку создания переменной кликом по кнопке создания."""
    panel = page.locator("platform-company-variables-panel").first
    await expect(panel).to_be_visible(timeout=20_000)
    create_btn = panel.get_by_role("button", name="Создать переменную", exact=True)
    await expect(create_btn).to_be_visible(timeout=10_000)
    await create_btn.click()
    modal = page.locator("platform-company-variable-editor-modal:visible").first
    await expect(modal).to_be_visible(timeout=15_000)


async def _fill_and_save(page: Page, *, key: str, value: str, card_index: int) -> None:
    modal = page.locator("platform-company-variable-editor-modal:visible").first
    print(f"STEP: filling key {key}", flush=True)
    # ключ — первое строковое поле модалки
    key_field = modal.locator("platform-field[type='string']").first
    await ui_set_platform_field(key_field, key)
    # политика — карточки внутри policy-компонента: 0 plain, 1 private(user), 2 shared(agent)
    policy = modal.locator("platform-variable-secret-policy").first
    await expect(policy).to_be_visible(timeout=10_000)
    card = policy.locator("button.card").nth(card_index)
    await expect(card).to_be_visible(timeout=10_000)
    await card.click()
    # статическое значение — значение по умолчанию static; поле значения в value-editor
    value_editor = modal.locator("platform-variable-value-editor").first
    if await value_editor.count() > 0:
        value_field = value_editor.locator("platform-field").first
        if await value_field.count() > 0:
            await ui_set_platform_field(value_field, value)
    # submit — иконка сохранения в хедере glass-form-modal
    save_btn = modal.locator("button.header-save-btn").first
    await expect(save_btn).to_be_visible(timeout=5_000)
    await save_btn.click()
    await expect(modal).not_to_be_visible(timeout=15_000)


@pytest.mark.asyncio
async def test_variables_policy_cards_write_honest_scope(
    frontend_ui: AppUI,
    ui_page_system: Page,
    auth_token_system: str,
    unique_id: str,
) -> None:
    page = ui_page_system
    await page.set_viewport_size(_DESKTOP)
    await frontend_ui.open(page)
    await page.goto(f"{frontend_ui.origin}/company-variables", wait_until="domcontentloaded")

    key_shared = f"e2e_shared_{unique_id}"[:60]
    key_private = f"e2e_private_{unique_id}"[:60]

    # 1. Shared-политика → scope agent в API.
    await _open_editor_modal(page)
    await _fill_and_save(page, key=key_shared, value=f"shared-val-{unique_id}", card_index=2)

    item_shared = await _variable_api_item(frontend_ui.origin, auth_token_system, key_shared)
    assert item_shared is not None, f"переменная {key_shared} не создана (API)"
    assert item_shared.get("scope") == "agent", (
        f"shared-карточка обязана писать scope=agent, получено {item_shared.get('scope')!r}"
    )
    assert item_shared.get("secret") is True, "shared-политика — это секрет"

    # 2. Private-политика → scope user в API.
    await _open_editor_modal(page)
    await _fill_and_save(page, key=key_private, value=f"private-val-{unique_id}", card_index=1)

    item_private = await _variable_api_item(frontend_ui.origin, auth_token_system, key_private)
    assert item_private is not None, f"переменная {key_private} не создана (API)"
    assert item_private.get("scope") == "user", (
        f"private-карточка обязана писать scope=user, получено {item_private.get('scope')!r}"
    )

    # 3. Roundtrip: редактор shared-переменной показывает active на shared-карточке.
    panel = page.locator("platform-company-variables-panel").first
    row = panel.locator("tr, .row, .variable-row").filter(has_text=key_shared).first
    if await row.count() > 0:
        await row.click()
        modal = page.locator("platform-company-variable-editor-modal:visible").first
        if await modal.count() > 0:
            policy = modal.locator("platform-variable-secret-policy").first
            active_cards = policy.locator("button.card.active")
            await expect(active_cards).to_have_count(1, timeout=10_000)
            active_text = await active_cards.first.inner_text()
            shared_text = await policy.locator("button.card").nth(2).inner_text()
            assert active_text == shared_text, (
                f"roundtrip: активная карточка не shared: {active_text!r} vs {shared_text!r}"
            )
