"""Приёмочная спека scope-бейджей заметок памяти в NetWorkle (scopes.mdc).

Проверяет на живом стеке в Chromium, что scope-штампы триумвирата видимы
пользователю: заметка, записанная retain-пайплайном со штампом в metadata
(production-путь llm_context_memory), показывает бейдж скоупа в мета-ленте
карточки — память перестаёт быть невидимой по границам видимости.
"""

from __future__ import annotations

import pytest
from playwright.async_api import Page, ViewportSize, expect

from urllib.parse import urlparse, urlunparse

import httpx2

from tests.ui.apps import SERVICE_UI_REGISTRY
from tests.ui.e2e.crm_activity_tasks_helpers import (
    CRM_API_PREFIX,
    _crm_client,
    crm_api_create_entity,
    crm_api_ensure_entity_type,
)
from tests.ui.e2e_worker import ui_e2e_scope_headers
from tests.ui.harness import AppUI

_DESKTOP = ViewportSize(width=1440, height=900)


async def _retain_with_stamp(
    origin: str, auth_token: str, *, namespace: str, unique_id: str, stamp: dict[str, str], tag: str
) -> str:
    async with _crm_client(origin, auth_token) as client:
        response = await client.post(
            f"{CRM_API_PREFIX}/memory/retain",
            json={
                "namespace": namespace,
                "content": f"Факт памяти {tag} {unique_id}: поставщик зелени Луч",
                "idempotency_key": f"badge-{tag}-{unique_id}",
                "title": f"Заметка {tag} {unique_id}",
                "metadata": {**stamp, "source": "llm_context_window"},
            },
        )
    assert response.status_code in (200, 202), f"retain failed: {response.status_code} {response.text[:200]}"
    note_id = response.json().get("note_id")
    assert isinstance(note_id, str) and note_id, "retain response must contain note_id"
    return note_id


@pytest.mark.asyncio
async def test_note_scope_badges_render_triumvirate(
    crm_ui: AppUI,
    ui_page_system: Page,
    auth_token_system: str,
    system_user_id: str,
    unique_id: str,
) -> None:
    page = ui_page_system
    # Personal namespace владельца — production-цель retain для user-scope слоя
    # (require_memory_writable_namespace: personal принимает без bank-флага).
    parsed = urlparse(crm_ui.origin)
    frontend_port = SERVICE_UI_REGISTRY["frontend"].port
    frontend_origin = urlunparse(parsed._replace(netloc=f"{parsed.hostname}:{frontend_port}"))
    async with httpx2.AsyncClient(
        base_url=frontend_origin,
        cookies={"auth_token": auth_token_system},
        headers=ui_e2e_scope_headers(),
        timeout=30.0,
    ) as client:
        ensure_resp = await client.get("/frontend/api/namespaces/me/personal")
        assert ensure_resp.status_code == 200, f"personal ensure: {ensure_resp.status_code} {ensure_resp.text[:160]}"
        namespace = ensure_resp.json()["name"]

    cases = [
        ("agent", {"scope": "agent"}),
        ("user", {"scope": "user", "subject_user_id": system_user_id}),
        ("session", {"scope": "session", "session_id": f"sess-{unique_id}"}),
    ]
    notes: dict[str, str] = {}
    for tag, stamp in cases:
        notes[tag] = await _retain_with_stamp(
            crm_ui.origin, auth_token_system,
            namespace=namespace, unique_id=unique_id, stamp=stamp, tag=tag,
        )

    await page.set_viewport_size(_DESKTOP)
    await crm_ui.open(page)

    for tag, _stamp in cases:
        await page.goto(f"{crm_ui.origin}/crm/notes/{notes[tag]}", wait_until="domcontentloaded")
        card = page.locator("crm-note-card-view").first
        await expect(card).to_be_visible(timeout=20_000)
        badge = card.locator(f"[data-scope-stamp='{tag}']").first
        await expect(badge).to_be_visible(timeout=15_000)

    # Negative control: заметка без scope-штампа не показывает бейдж.
    plain_id = await _retain_with_stamp(
        crm_ui.origin, auth_token_system,
        namespace=namespace, unique_id=unique_id, stamp={}, tag="plain",
    )
    await page.goto(f"{crm_ui.origin}/crm/notes/{plain_id}", wait_until="domcontentloaded")
    card = page.locator("crm-note-card-view").first
    await expect(card).to_be_visible(timeout=20_000)
    await expect(card.locator("[data-scope-stamp]")).to_have_count(0, timeout=10_000)


@pytest.mark.asyncio
async def test_entity_detail_scope_badges_on_facts(
    crm_ui: AppUI,
    ui_page_system: Page,
    auth_token_system: str,
    system_user_id: str,
    unique_id: str,
) -> None:
    """Experience-факты несут те же штампы (llm_context_memory:498) — бейдж и в generic entity-detail."""
    page = ui_page_system
    parsed = urlparse(crm_ui.origin)
    frontend_port = SERVICE_UI_REGISTRY["frontend"].port
    frontend_origin = urlunparse(parsed._replace(netloc=f"{parsed.hostname}:{frontend_port}"))
    async with httpx2.AsyncClient(
        base_url=frontend_origin,
        cookies={"auth_token": auth_token_system},
        headers=ui_e2e_scope_headers(),
        timeout=30.0,
    ) as client:
        ensure_resp = await client.get("/frontend/api/namespaces/me/personal")
        assert ensure_resp.status_code == 200
        namespace = ensure_resp.json()["name"]

    await crm_api_ensure_entity_type(
        crm_ui.origin, auth_token_system, type_id="fact", name="Факт", namespace=namespace
    )
    fact_id = await crm_api_create_entity(
        crm_ui.origin,
        auth_token_system,
        entity_type="fact",
        name=f"Факт со scope {unique_id}",
        namespace=namespace,
        attributes={"scope": "user", "subject_user_id": system_user_id, "kind": "world"},
    )

    await page.set_viewport_size(_DESKTOP)
    await crm_ui.open(page)
    await page.goto(f"{crm_ui.origin}/crm/entities/{fact_id}", wait_until="domcontentloaded")

    detail = page.locator("crm-entity-detail-page").first
    await expect(detail).to_be_visible(timeout=20_000)
    badge = detail.locator("[data-scope-stamp='user']").first
    await expect(badge).to_be_visible(timeout=15_000)
