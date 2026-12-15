"""E2E: канал в пространстве и отправка сообщения."""

from __future__ import annotations

import pytest
from playwright.async_api import Page, expect

from tests.ui.e2e.sync_e2e_helpers import (
    sync_e2e_click_create_channel,
    sync_e2e_click_platform_button,
    sync_e2e_create_topic_channel_and_open,
    sync_e2e_open_with_namespace,
    sync_sidebar_channel_nav,
)
from tests.ui.harness import AppUI
from tests.ui.scenario_doc import ScenarioRecorder


@pytest.mark.scenario(
    service="sync",
    tag="channels",
    doc_slug="create-topic-channel",
    title="Sync: создание канала в пространстве",
    description=(
        "**Для чего:** Создайте канал для проекта и выберите пространство команды.\n\n"
        "**Какие проблемы решает:** маршрут показывает, где открыть форму, как задать понятное "
        "название и убедиться, что канал доступен в списке чатов.\n\n"
        "**Результат:** новый канал появится в боковой панели Sync."
    ),
    title_en="Sync: create a channel in a space",
    description_en=(
        "**Purpose:** Create a project channel in your team’s space.\n\n"
        "**Problems solved:** the guide shows where to open the form, how to enter a clear name, and "
        "how to verify that the channel is available in the chat list.\n\n"
        "**Result:** the new channel appears in the Sync sidebar."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(120)
async def test_user_creates_topic_channel(
    scenario: ScenarioRecorder,
    sync_ui: AppUI,
    ui_page_system: Page,
    unique_id: str,
) -> None:
    channel_name = f"Канал {unique_id}"

    await sync_e2e_open_with_namespace(sync_ui, ui_page_system, unique_id, suffix="ch")
    channel_list = ui_page_system.locator("sync-sidebar")
    await expect(channel_list).to_be_visible()
    await scenario.step(
        "Откройте список чатов Sync",
        ui_page_system,
        label_en="Open the Sync chat list",
        details="Откройте Sync и найдите боковую панель. Здесь отображаются доступные каналы и кнопка создания нового канала.",
        details_en="Open Sync and find the sidebar. It shows the available channels and the control for creating a channel.",
        screenshot_name="chat-list-opened",
        focus=channel_list,
    )

    await sync_e2e_click_create_channel(ui_page_system)
    ch_modal = ui_page_system.locator("sync-channel-create-modal")
    await expect(ch_modal).to_be_visible()
    await scenario.step(
        "Открыто создание канала",
        ui_page_system,
        label_en="Open channel creation",
        details="Нажмите кнопку создания канала в боковой панели. В открывшейся форме можно задать имя и параметры будущего обсуждения.",
        details_en="Select the channel creation control in the sidebar. The form lets you define the name and options for the discussion.",
        screenshot_name="channel-form-opened",
        focus=ch_modal,
    )

    await ch_modal.locator("input.field-pill-input").first.fill(channel_name)
    await scenario.step(
        "Введено название канала",
        ui_page_system,
        label_en="Enter the channel name",
        details="Введите короткое название, по которому коллеги узнают тему канала. Перед созданием проверьте текст в поле «Название».",
        details_en="Enter a short name that tells colleagues what the channel is for. Check the text in the Name field before creating it.",
        screenshot_name="channel-name-entered",
        focus=ch_modal.locator("input.field-pill-input").first,
    )

    await sync_e2e_click_platform_button(ch_modal, "Создать", "Create")
    await expect(sync_sidebar_channel_nav(ui_page_system, channel_name)).to_be_visible(
        timeout=30_000
    )
    await scenario.step(
        "Канал появился в сайдбаре",
        ui_page_system,
        label_en="Verify the channel in the sidebar",
        details="**Демонстрация результата.** Новый канал виден в боковой панели и готов к открытию.\n\n**Итог.** Вы умеете создавать тематический канал и проверять, что он доступен команде.",
        details_en="**Result demonstration.** The new channel is visible in the sidebar and ready to open.\n\n**Summary.** You can create a topic channel and verify that it is available to the team.",
        screenshot_name="channel-visible-in-sidebar",
        focus=None,
    )


@pytest.mark.scenario(
    service="sync",
    tag="chat",
    doc_slug="send-message-in-channel",
    title="Sync: отправка сообщения в канал",
    description=(
        "**Для чего:** Напишите в канал и проверьте, что сообщение появилось в ленте.\n\n"
        "**Какие проблемы решает:** инструкция помогает проверить выбранный чат, найти поле ввода и "
        "убедиться, что сообщение действительно появилось в ленте.\n\n"
        "**Результат:** текст будет виден среди сообщений канала."
    ),
    title_en="Sync: send a message in a channel",
    description_en=(
        "**Purpose:** Post to a channel and find the message in its history.\n\n"
        "**Problems solved:** the guide helps verify the active chat, find the composer, and confirm "
        "that the message was posted to the feed.\n\n"
        "**Result:** the text is visible among the channel messages."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_user_sends_message_in_channel(
    scenario: ScenarioRecorder,
    sync_ui: AppUI,
    ui_page_system: Page,
    unique_id: str,
) -> None:
    message_text = f"Привет из E2E {unique_id}"

    await sync_e2e_open_with_namespace(sync_ui, ui_page_system, unique_id, suffix="msg")
    await sync_e2e_create_topic_channel_and_open(
        ui_page_system,
        unique_id,
        channel_prefix="Общий",
    )

    await expect(ui_page_system.locator("sync-channel-page")).to_be_visible()
    channel_page = ui_page_system.locator("sync-channel-page")
    await scenario.step(
        "Откройте нужный канал",
        ui_page_system,
        label_en="Open the required channel",
        details="Выберите канал в боковой панели. В центре должны появиться его лента и поле для нового сообщения.",
        details_en="Select the channel in the sidebar. Its feed and message composer should appear in the center.",
        screenshot_name="channel-chat-opened",
        focus=channel_page,
    )

    composer = ui_page_system.locator("sync-message-composer")
    await expect(composer).to_be_visible()
    textarea = composer.locator('textarea[data-canon="composer"]')
    await scenario.step(
        "Найдите поле сообщения",
        ui_page_system,
        label_en="Find the message field",
        details="Найдите поле ввода внизу чата. Сообщение из него будет отправлено именно в открытый канал.",
        details_en="Find the composer at the bottom of the chat. Text entered there is sent to the currently open channel.",
        screenshot_name="message-field-ready",
        focus=textarea,
    )
    await textarea.fill(message_text)
    await expect(textarea).to_have_value(message_text)
    await scenario.step(
        "Введите текст сообщения",
        ui_page_system,
        label_en="Enter the message text",
        details="Введите текст и проверьте его перед отправкой. Это помогает избежать сообщения не в тот канал или с незавершённой формулировкой.",
        details_en="Enter the text and review it before sending. This prevents posting to the wrong channel or sending an unfinished message.",
        screenshot_name="message-text-entered",
        focus=textarea,
    )
    await composer.locator('button.send').click()
    await expect(
        ui_page_system.locator("sync-message-bubble").get_by_text(message_text, exact=True)
    ).to_be_visible(timeout=30_000)
    await scenario.step(
        "Проверьте сообщение в ленте",
        ui_page_system,
        label_en="Verify the message in the feed",
        details="**Демонстрация результата.** В ленте виден отправленный текст, поэтому сообщение доступно участникам канала.\n\n**Итог.** Вы умеете выбрать канал, подготовить сообщение и проверить его отправку.",
        details_en="**Result demonstration.** The posted text is visible in the feed, so channel members can read it.\n\n**Summary.** You can select a channel, prepare a message, and verify that it was sent.",
        screenshot_name="message-visible-in-feed",
        focus=None,
    )
