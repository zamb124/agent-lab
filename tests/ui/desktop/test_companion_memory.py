"""Детерминированный desktop E2E памяти Lara в настоящем окне companion."""

from __future__ import annotations

import json

import pytest
from playwright.async_api import Page, expect

from apps.networkle.models.networkle_entity import NetworkleEntity
from core.clients.llm.mock import setup_mock_responses_redis
from core.clients.redis_client import RedisClient
from core.config import get_settings
from core.types import JsonObject
from tests.ui.desktop.assertions import assert_turn_completes
from tests.ui.desktop.networkle_memory_helpers import (
    ensure_agent_memory_namespace,
    seed_agent_memory_fact,
)
from tests.ui.desktop.harness import DesktopBridge, open_companion
from tests.ui.e2e_worker import ui_e2e_company_id, ui_e2e_test_scope
from tests.ui.harness import AppUI

_LARA_MEMORY_NAMESPACE = "lara-memory"


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180, func_only=True)
async def test_desktop_companion_lara_memory_journey(
    desktop: DesktopBridge,
    networkle_ui: AppUI,
    auth_token_system: str,
    unique_id: str,
) -> None:
    """Мозг виден до первого сообщения; после него recall/retain раскрываются, граф живой.

    Единственный мок — ответ LLM. Память, интерфейс агента, IPC входа, A2A-стрим,
    чипы активности и NetWorkle-ссылка проходят через реальный стек и реальный
    `linnex-core` из desktop harness.
    """
    page: Page = desktop.page
    marker = f"dm{unique_id}"
    fact_name = f"DM{unique_id}"
    final_answer = f"memory-desktop-final-{unique_id}"
    for memory_namespace in (_LARA_MEMORY_NAMESPACE, "sales-assistant-memory"):
        _ = await NetworkleEntity.objects.filter(
            company_id=ui_e2e_company_id(), namespace=memory_namespace
        ).delete()
    await ensure_agent_memory_namespace(
        networkle_ui.origin,
        auth_token_system,
        namespace=_LARA_MEMORY_NAMESPACE,
    )
    await seed_agent_memory_fact(
        networkle_ui.origin,
        auth_token_system,
        namespace=_LARA_MEMORY_NAMESPACE,
        name=fact_name,
        description=f"Desktop memory probe {marker}: Lara должна вспомнить этот факт.",
    )

    memory_analysis: JsonObject = {
        "note": {
            "entity_type": "note",
            "name": f"Desktop memory window {unique_id}",
            "description": "LLM window retained for the desktop memory E2E.",
            "attributes": {},
            "confidence": 0.9,
        },
        "entities": [],
        "relationships": [],
        "metadata": {"dates_mentioned": [], "places_mentioned": [], "key_topics": []},
        "attachment_summaries": [],
    }
    redis_client = RedisClient(get_settings().database.redis_url)
    try:
        await setup_mock_responses_redis(
            redis_client,
            [
                {"type": "text", "content": final_answer},
                # Retain — настоящий NETWORKLE note analysis после ответа агента. Без
                # второго structured response durable memory_write законно ретраится,
                # а финальный ход не доходит до ленты.
                {"type": "text", "content": json.dumps(memory_analysis, ensure_ascii=False)},
            ],
            test_scope=ui_e2e_test_scope(),
        )
    finally:
        await redis_client.close()

    await page.context.add_cookies([
        {"name": "language", "value": "ru", "url": desktop.host},
    ])
    _ = await page.context.add_init_script("localStorage.setItem('platform:core:locale', 'ru');")

    shell = await open_companion(page, desktop)
    await shell.locator("button.cta").click()
    await expect(shell.locator(".bar")).to_be_visible(timeout=60_000)

    chat = shell.locator('platform-flow-ui[flow-id="lara"]')
    await expect(chat).to_be_visible(timeout=45_000)
    # Desktop — внешний origin относительно платформенного SPA: companion обязан
    # передать канонический адрес платформы, а не оставлять memory-link root-relative.
    await expect(chat).to_have_attribute("platform-ui-origin", desktop.host)
    composer = chat.locator('textarea[data-canon="composer"]').first
    await expect(composer).to_be_visible(timeout=45_000)

    # До первого сообщения банк уже известен из GET /{flow}/interface — без
    # синтетической runtime-активности и без ожидания первого recall.
    brains = chat.locator("flow-ui-memory-brains")
    await expect(brains).to_be_visible(timeout=30_000)
    brain_buttons = brains.locator("button.brain-btn")
    await expect(brain_buttons).to_have_count(1, timeout=15_000)
    await expect(brain_buttons.first).to_have_attribute("title", _LARA_MEMORY_NAMESPACE)

    await composer.fill(f"Что записано про {marker}?")
    await composer.press("Enter")

    await assert_turn_completes(page, chat, final_answer)

    # Retain детерминированно закрывает префикс LLM-окна этой же сессии: после
    # финального ответа банк должен показать запись, а не только чтение. Ждём
    # его до кликов по details: пока ход активен, flow-ui перерисовывает ленту.
    retain_chip = chat.locator(".fu-chip[data-kind='memory_retain']").first
    await expect(retain_chip).to_be_visible(timeout=30_000)

    # Recall — не только факт обращения, но и прозрачные expandable entries.
    recall_chip = chat.locator(".fu-chip[data-kind='memory']").first
    await expect(recall_chip).to_be_visible(timeout=30_000)
    await recall_chip.locator("summary").dispatch_event("click")  # pyright: ignore[reportUnknownMemberType]
    recall_detail = recall_chip.locator(".memory-detail")
    await expect(recall_detail).to_be_visible(timeout=5_000)
    await expect(recall_detail).to_contain_text(fact_name, timeout=5_000)
    await expect(recall_detail).to_contain_text(_LARA_MEMORY_NAMESPACE, timeout=5_000)
    await recall_chip.locator("summary").dispatch_event("click")  # pyright: ignore[reportUnknownMemberType]

    await retain_chip.locator("summary").dispatch_event("click")  # pyright: ignore[reportUnknownMemberType]
    retain_detail = retain_chip.locator(".memory-detail")
    await expect(retain_detail).to_be_visible(timeout=5_000)
    await expect(retain_detail).to_contain_text(_LARA_MEMORY_NAMESPACE, timeout=5_000)
    await retain_chip.locator("summary").dispatch_event("click")  # pyright: ignore[reportUnknownMemberType]

    # Панель мозга: живой session graph с использованной записью и лентой recall/retain.
    await brain_buttons.first.click()
    panel = brains.locator(".panel").first
    await expect(panel).to_be_visible(timeout=5_000)
    await expect(panel.locator(".graph-zone")).to_contain_text(fact_name, timeout=10_000)
    await expect(panel.locator(".feed")).to_contain_text(fact_name, timeout=10_000)
    await expect(panel.locator(".graph-zone > svg.graph-svg")).to_be_visible(timeout=5_000)
    panel_box = await panel.bounding_box()
    head_box = await panel.locator(".panel-head").bounding_box()
    assert panel_box is not None
    assert head_box is not None
    assert panel_box["y"] <= 1
    assert head_box["y"] >= panel_box["y"] - 1
    assert head_box["height"] > 45

    # NetWorkle link — внешняя платформенная ссылка. В desktop root-relative
    # `/networkle/...` вёл бы на origin companion; контракт — absolute URL `credentials.host`.
    networkle = panel.locator("a.networkle-link")
    await expect(networkle).to_have_attribute(
        "href", f"{desktop.host}/networkle/namespaces/{_LARA_MEMORY_NAMESPACE}"
    )
    await expect(networkle).to_have_attribute("target", "_blank")
