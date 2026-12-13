"""E2E: настройки Sync defaults (company workspace ``default``)."""

from __future__ import annotations

import re

import pytest
from playwright.async_api import Page, expect

from tests.ui.e2e.sync_e2e_helpers import (
    sync_e2e_click_platform_button,
    sync_e2e_open_sync_defaults,
    sync_e2e_open_with_namespace,
)
from tests.ui.harness import AppUI
from tests.ui.scenario_doc import ScenarioRecorder


@pytest.mark.scenario(
    service="sync",
    tag="spaces",
    doc_slug="edit-space-name",
    title="Sync: настройки транскрипции",
    description=(
        "**Для чего:** эта инструкция поможет включить автоматическую транскрипцию "
        "голосовых сообщений в Sync.\n\n"
        "**Какие проблемы решает:** участникам не придётся прослушивать каждое "
        "голосовое сообщение, чтобы понять его содержание; Sync подготовит текст.\n\n"
        "**Результат:** настройка будет сохранена и останется включённой при "
        "повторном открытии окна."
    ),
    title_en="Sync: transcription defaults",
    description_en=(
        "**Purpose:** this guide helps you enable automatic transcription for "
        "voice messages in Sync.\n\n"
        "**Problems it solves:** members can understand voice messages without "
        "listening to each recording because Sync prepares the text.\n\n"
        "**Result:** the setting is saved and remains enabled when the window is "
        "opened again."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(120)
async def test_user_edits_space_name(
    scenario: ScenarioRecorder,
    sync_ui: AppUI,
    ui_page_system: Page,
    unique_id: str,
) -> None:
    await sync_e2e_open_with_namespace(sync_ui, ui_page_system, unique_id, suffix="settings")
    await scenario.step(
        "Откройте Sync",
        ui_page_system,
        label_en="Open Sync",
        screenshot_name="sync-chat-list-opened",
        focus=None,
        details=(
            "Откройте Sync и дождитесь появления списка чатов. В верхней части "
            "боковой панели находится кнопка настроек пространства."
        ),
        details_en=(
            "Open Sync and wait for the chat list to appear. The workspace "
            "settings button is located at the top of the sidebar."
        ),
    )

    settings_button = ui_page_system.locator("sync-chat-list .header-action-btn").filter(
        has=ui_page_system.locator('platform-icon[name="settings"]')
    ).first
    await expect(settings_button).to_be_visible(timeout=15_000)
    await scenario.step(
        "Откройте настройки пространства",
        ui_page_system,
        label_en="Open the workspace settings",
        screenshot_name="settings-button-ready",
        focus=settings_button,
        details=(
            "Нажмите кнопку с шестерёнкой над списком чатов. Она открывает общие "
            "настройки Sync для текущего пространства компании."
        ),
        details_en=(
            "Select the gear button above the chat list. It opens the shared Sync "
            "settings for the current company workspace."
        ),
    )
    edit_modal = await sync_e2e_open_sync_defaults(ui_page_system)
    await expect(edit_modal.locator(".modal-title")).to_contain_text(
        re.compile(r"Sync-настройки пространства|Namespace sync settings")
    )

    transcribe_switch = edit_modal.locator(".row").filter(
        has_text=re.compile(r"Авто-транскрипция голосовых|Auto-transcribe voice messages")
    ).locator("platform-switch")
    toggle = transcribe_switch.get_by_role("switch")
    if await toggle.is_checked():
        await toggle.click()
        await expect(toggle).not_to_be_checked()
    await toggle.click()
    await expect(toggle).to_be_checked()
    await scenario.step(
        "Включите авто-транскрипцию",
        ui_page_system,
        label_en="Enable automatic transcription",
        screenshot_name="auto-transcription-enabled",
        focus=transcribe_switch,
        details=(
            "Включите переключатель «Авто-транскрипция голосовых». Отметка на "
            "переключателе показывает, что новые голосовые сообщения получат текст."
        ),
        details_en=(
            "Enable the Auto-transcribe voice messages switch. Its checked state "
            "shows that new voice messages will receive a text transcription."
        ),
    )

    save_button = edit_modal.locator("platform-button").filter(
        has_text=re.compile(r"Сохранить|Save")
    ).first
    await expect(save_button).to_be_visible()
    await scenario.step(
        "Сохраните настройку",
        ui_page_system,
        label_en="Save the setting",
        screenshot_name="transcription-ready-to-save",
        focus=save_button,
        details=(
            "Нажмите «Сохранить» внизу окна. Окно закроется после записи настройки "
            "для пространства компании."
        ),
        details_en=(
            "Select Save at the bottom of the window. The dialog closes after the "
            "setting is stored for the company workspace."
        ),
    )
    await sync_e2e_click_platform_button(edit_modal, "Сохранить", "Save")
    await expect(edit_modal).to_be_hidden(timeout=30_000)

    edit_modal = await sync_e2e_open_sync_defaults(ui_page_system)
    transcribe_switch = edit_modal.locator(".row").filter(
        has_text=re.compile(r"Авто-транскрипция голосовых|Auto-transcribe voice messages")
    ).locator("platform-switch")
    await expect(transcribe_switch.get_by_role("switch")).to_be_checked(timeout=15_000)
    await scenario.step(
        "Проверьте сохранённую настройку",
        ui_page_system,
        label_en="Verify the saved setting",
        screenshot_name="transcription-setting-saved",
        focus=None,
        details=(
            "**Демонстрация результата.** После повторного открытия настроек "
            "переключатель авто-транскрипции остаётся включённым. Это подтверждает "
            "сохранение выбора.\n\n"
            "**Итог.** Вы умеете включить и проверить автоматическую транскрипцию "
            "голосовых сообщений в пространстве Sync."
        ),
        details_en=(
            "**Result demonstration.** After reopening the settings, the automatic "
            "transcription switch remains enabled, confirming that the choice was saved.\n\n"
            "**Summary.** You can now enable and verify automatic voice-message "
            "transcription in a Sync workspace."
        ),
    )
