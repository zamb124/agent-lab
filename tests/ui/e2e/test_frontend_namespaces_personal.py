"""Приёмочная спека personal namespaces в admin-консоли (scopes.mdc).

Owner-only hardening не должен был сломать легитимную видимость: admin компании
видит personal namespaces в консоли (metadata, не content — content FGA-gated),
а фильтр по kind=personal работает. Это регрессия наблюдаемости скоупов в UI.
"""

from __future__ import annotations

import pytest
from playwright.async_api import Page, ViewportSize, expect

import httpx2

from tests.ui.harness import AppUI

_DESKTOP = ViewportSize(width=1440, height=900)


@pytest.mark.asyncio
async def test_admin_console_lists_personal_namespaces(
    frontend_ui: AppUI,
    ui_page_system: Page,
    auth_token_system: str,
    system_user_id: str,
) -> None:
    page = ui_page_system
    # Предусловие: personal namespace создаётся лениво — ensure через API владельца.
    async with httpx2.AsyncClient(
        base_url=frontend_ui.origin, cookies={"auth_token": auth_token_system}, timeout=30.0
    ) as client:
        ensure_resp = await client.get("/frontend/api/namespaces/me/personal")
        assert ensure_resp.status_code == 200, f"personal ensure сломан: {ensure_resp.status_code}"

    await page.set_viewport_size(_DESKTOP)
    await frontend_ui.open(page)
    await page.goto(f"{frontend_ui.origin}/namespaces", wait_until="domcontentloaded")

    ns_page = page.locator("frontend-namespaces-page, platform-namespaces-page").first
    await expect(ns_page).to_be_visible(timeout=20_000)

    # Фильтр personal — третья filter-tag (all, company_workspace, personal).
    personal_filter = ns_page.locator("button.filter-tag").nth(2)
    await expect(personal_filter).to_be_visible(timeout=10_000)
    await personal_filter.click()

    # Personal namespace владельца — карточка в .grid с именем в meta.
    personal_name = f"user-{system_user_id}"
    card = ns_page.locator(".grid .card").filter(has_text=personal_name).first
    await expect(card).to_be_visible(timeout=15_000)
