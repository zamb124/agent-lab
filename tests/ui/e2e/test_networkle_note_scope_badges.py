"""Бейджи видимых заметок и границы видимости памяти в NetWorkle.

Сессионная запись доступна из создавшего её исполнения. В браузере
проверяем состояние недоступной карточки. Вид самого бейджа сессии
проверяется в browser/networkle/note-format-opacity.spec.ts.
"""

from __future__ import annotations

from urllib.parse import urlparse, urlunparse

import httpx2
import pytest
from playwright.async_api import Page, ViewportSize, expect

from apps.networkle.di import NetworkleDi
from apps.networkle.models.api import EntityCreate, EntityResponse
from apps.networkle.realtime.operations import (
    NetworkleEntityIdPayload,
    op_entities_create,
    op_entities_item,
)
from core.context import reset_context, set_context
from core.models.context_models import Context
from core.models.identity_models import Company, User
from tests.ui.apps import SERVICE_UI_REGISTRY
from tests.ui.e2e.networkle_activity_tasks_helpers import (
    NETWORKLE_API_PREFIX,
    _networkle_client,
    networkle_api_create_entity,
    networkle_api_ensure_entity_type,
)
from tests.ui.e2e.ui_gallery import OUT
from tests.ui.e2e_worker import ui_e2e_company_id, ui_e2e_scope_headers
from tests.ui.harness import AppUI

_DESKTOP = ViewportSize(width=1440, height=900)


async def _create_session_note(
    networkle_di: NetworkleDi, test_context: Context, user_id: str, namespace: str, unique_id: str,
) -> str:
    """Сессионную заметку создаёт исполнение. Обычный запрос браузера не несёт его сессию."""
    user = await User.get(user_id)
    company = await Company.get(ui_e2e_company_id())
    assert user and company and test_context.session_id
    execution = Context(
        user=user, active_company=company, user_companies=[company],
        session_id=f"{test_context.session_id}-{unique_id}", channel=test_context.channel,
    )
    token = set_context(execution)
    try:
        # Здесь нужна стабильная карточка, без параллельного фонового анализа retain.
        created = await op_entities_create(
            EntityCreate(
                entity_type="note",
                namespace=namespace,
                name=f"Заметка session {unique_id}",
                description="Поставщик зелени Луч",
                attributes={"scope": "session", "session_id": execution.session_id},
            ),
            user=user,
            di=networkle_di,
        )
        assert created.attributes["scope"] == "session"
        assert created.attributes["session_id"] == execution.session_id
        note = await op_entities_item(NetworkleEntityIdPayload(entity_id=created.entity_id), user=user, di=networkle_di)
        assert isinstance(note, EntityResponse)
        assert note.attributes["scope"] == "session"
        assert note.attributes["session_id"] == execution.session_id
        return created.entity_id
    finally:
        reset_context(token)


async def _retain_with_stamp(
    origin: str, auth_token: str, *, namespace: str, unique_id: str, stamp: dict[str, str], tag: str
) -> str:
    async with _networkle_client(origin, auth_token) as client:
        response = await client.post(
            f"{NETWORKLE_API_PREFIX}/memory/retain",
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
@pytest.mark.timeout(90)
async def test_note_scope_badges_render_triumvirate(
    networkle_ui: AppUI,
    networkle_di: NetworkleDi,
    test_context: Context,
    ui_page_system: Page,
    auth_token_system: str,
    system_user_id: str,
    unique_id: str,
) -> None:
    page = ui_page_system
    # Personal namespace владельца — production-цель retain для user-scope слоя
    # (require_memory_writable_namespace: personal принимает без bank-флага).
    parsed = urlparse(networkle_ui.origin)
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
    ]
    notes: dict[str, str] = {}
    for tag, stamp in cases:
        notes[tag] = await _retain_with_stamp(
            networkle_ui.origin, auth_token_system,
            namespace=namespace, unique_id=unique_id, stamp=stamp, tag=tag,
        )

    session_note = await _create_session_note(networkle_di, test_context, system_user_id, namespace, unique_id)
    await page.set_viewport_size(_DESKTOP)
    await networkle_ui.open(page)

    for tag, note_id in notes.items():
        await page.goto(f"{networkle_ui.origin}/networkle/notes/{note_id}", wait_until="domcontentloaded")
        card = page.locator("networkle-note-card-view").first
        await expect(card).to_be_visible(timeout=20_000)
        badge = card.locator(f"[data-scope-stamp='{tag}']").first
        await expect(badge).to_be_visible(timeout=15_000)

        await page.evaluate("document.fonts.ready")
        await page.screenshot(path=OUT / "networkle" / f"note-scope-{tag}.png", animations="disabled")

    await page.goto(f"{networkle_ui.origin}/networkle/notes/{session_note}", wait_until="domcontentloaded")
    unavailable = page.locator("networkle-note-page platform-empty-state[icon=warning]")
    await expect(unavailable).to_be_visible(timeout=20_000)
    await expect(unavailable).to_have_attribute("title", "Заметка не найдена")
    await expect(page.locator("networkle-note-card-view")).to_have_count(0)
    await expect(page.get_by_text(f"Заметка session {unique_id}")).to_have_count(0)
    await page.screenshot(path=OUT / "networkle" / "note-session-unavailable.png", animations="disabled")

    # Negative control: заметка без scope-штампа не показывает бейдж.
    plain_id = await _retain_with_stamp(
        networkle_ui.origin, auth_token_system,
        namespace=namespace, unique_id=unique_id, stamp={}, tag="plain",
    )
    await page.goto(f"{networkle_ui.origin}/networkle/notes/{plain_id}", wait_until="domcontentloaded")
    card = page.locator("networkle-note-card-view").first
    await expect(card).to_be_visible(timeout=20_000)
    await expect(card.locator("[data-scope-stamp]")).to_have_count(0, timeout=10_000)


@pytest.mark.asyncio
async def test_entity_detail_scope_badges_on_facts(
    networkle_ui: AppUI,
    ui_page_system: Page,
    auth_token_system: str,
    system_user_id: str,
    unique_id: str,
) -> None:
    """Experience-факты несут те же штампы (llm_context_memory:498) — бейдж и в generic entity-detail."""
    page = ui_page_system
    parsed = urlparse(networkle_ui.origin)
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

    await networkle_api_ensure_entity_type(
        networkle_ui.origin, auth_token_system, type_id="fact", name="Факт", namespace=namespace
    )
    fact_id = await networkle_api_create_entity(
        networkle_ui.origin,
        auth_token_system,
        entity_type="fact",
        name=f"Факт со scope {unique_id}",
        namespace=namespace,
        attributes={"scope": "user", "subject_user_id": system_user_id, "kind": "world"},
    )

    await page.set_viewport_size(_DESKTOP)
    await networkle_ui.open(page)
    await page.goto(f"{networkle_ui.origin}/networkle/entities/{fact_id}", wait_until="domcontentloaded")

    detail = page.locator("networkle-entity-detail-page").first
    await expect(detail).to_be_visible(timeout=20_000)
    badge = detail.locator("[data-scope-stamp='user']").first
    await expect(badge).to_be_visible(timeout=15_000)
