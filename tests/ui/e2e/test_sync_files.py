"""E2E: вложение изображения в сообщение."""

from __future__ import annotations

import pytest
from playwright.async_api import Page, expect

from tests.ui.e2e.sync_e2e_helpers import (
    sync_e2e_create_topic_channel_and_open,
    sync_e2e_open_with_namespace,
)
from tests.ui.harness import AppUI
from tests.ui.scenario_doc import ScenarioRecorder

# Минимальный валидный PNG 1x1 (серый пиксель).
_MIN_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
    b"\x00\x00\x05\x00\x01\r\n-\xdb\x00\x00\x00\x00IEND\xaeB`\x82"
)


@pytest.mark.scenario(
    service="sync",
    tag="files",
    doc_slug="message-with-image",
    title="Sync: отправка сообщения с изображением",
    description=(
        "**Для чего:** эта инструкция поможет отправить изображение с подписью "
        "в канале Sync.\n\n"
        "**Какие проблемы решает:** вы узнаете, как выбрать файл, проверить "
        "вложение до отправки и убедиться, что коллеги увидят изображение в ленте.\n\n"
        "**Результат:** в канале появится сообщение с подписью и превью изображения."
    ),
    title_en="Sync: send a message with an image",
    description_en=(
        "**Purpose:** this guide helps you send an image with a caption in a Sync "
        "channel.\n\n"
        "**Problems it solves:** you will learn how to select a file, check the "
        "attachment before sending, and confirm that colleagues can see it in the feed.\n\n"
        "**Result:** the channel shows a message with the caption and an image preview."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_user_sends_message_with_image_attachment(
    scenario: ScenarioRecorder,
    sync_ui: AppUI,
    ui_page_system: Page,
    unique_id: str,
    tmp_path,
) -> None:
    caption = f"Фото {unique_id}"

    png_path = tmp_path / "e2e.png"
    png_path.write_bytes(_MIN_PNG)

    await sync_e2e_open_with_namespace(sync_ui, ui_page_system, unique_id, suffix="file")
    await sync_e2e_create_topic_channel_and_open(
        ui_page_system,
        unique_id,
        channel_prefix="Канал файлов",
    )
    await scenario.step(
        "Откройте нужный канал",
        ui_page_system,
        label_en="Open the target channel",
        screenshot_name="channel-ready-for-message",
        focus=None,
        details=(
            "Откройте канал, в котором нужно поделиться изображением. Внизу ленты "
            "доступно поле сообщения с кнопкой добавления файла."
        ),
        details_en=(
            "Open the channel where you want to share the image. The message "
            "composer at the bottom includes the control for adding a file."
        ),
    )

    composer = ui_page_system.locator("sync-message-composer")
    file_input = composer.locator("input#photopick")
    await expect(file_input).to_be_attached()
    await file_input.set_input_files(str(png_path))
    attachment = composer.locator(".att").filter(has_text="e2e.png")
    await expect(attachment).to_be_visible(timeout=30_000)
    await scenario.step(
        "Проверьте выбранное изображение",
        ui_page_system,
        label_en="Check the selected image",
        screenshot_name="image-attached",
        focus=attachment,
        details=(
            "Выберите изображение на устройстве. Перед отправкой в области сообщения "
            "появится карточка файла «e2e.png», чтобы вы могли проверить вложение."
        ),
        details_en=(
            "Select an image from your device. A file card named e2e.png appears "
            "in the composer so you can verify the attachment before sending."
        ),
    )
    message_input = composer.locator('textarea[data-canon="composer"]')
    await message_input.fill(caption)
    await expect(message_input).to_have_value(caption)
    await scenario.step(
        "Добавьте подпись и отправьте сообщение",
        ui_page_system,
        label_en="Add a caption and send the message",
        screenshot_name="caption-ready-to-send",
        focus=message_input,
        details=(
            "Введите короткую подпись в поле сообщения и нажмите кнопку отправки. "
            "Подпись объяснит коллегам, что изображено во вложении."
        ),
        details_en=(
            "Enter a short caption in the message field and select Send. The "
            "caption gives colleagues context for the attached image."
        ),
    )
    await composer.locator('button.send').click()

    await expect(ui_page_system.locator("sync-message-bubble").get_by_text(caption, exact=True)).to_be_visible(
        timeout=60_000
    )
    await expect(ui_page_system.locator("sync-message-bubble").locator(".image-wrap img")).to_be_visible(
        timeout=15_000
    )
    await scenario.step(
        "Проверьте изображение в ленте",
        ui_page_system,
        label_en="Verify the image in the feed",
        screenshot_name="image-message-visible",
        focus=None,
        details=(
            "**Демонстрация результата.** В ленте канала видны отправленная подпись "
            "и превью изображения. Это подтверждает, что вложение доступно участникам.\n\n"
            "**Итог.** Вы умеете прикрепить изображение, добавить пояснение и "
            "проверить отправленное сообщение в Sync."
        ),
        details_en=(
            "**Result demonstration.** The channel feed shows the sent caption and "
            "image preview, confirming that the attachment is available to members.\n\n"
            "**Summary.** You can now attach an image, add context, and verify the "
            "sent message in Sync."
        ),
    )
