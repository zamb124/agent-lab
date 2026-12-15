"""Playwright L2 visual documentation for platform-audio-message-player."""

from __future__ import annotations

import re

import pytest
from playwright.async_api import expect

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-audio-message-player",
    variant="default",
    doc_slug="platform-audio-message-player",
    title="Плеер голосового сообщения",
    title_en="Voice message player",
    description="Проигрыватель показывает, какую часть записи вы уже прослушали.",
    description_en="The player shows how much of the recording you have heard.",
)
@pytest.mark.asyncio
async def test_platform_audio_message_player_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-audio-message-player", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await expect(root.get_by_role("slider")).to_have_attribute("max", re.compile(r"^(?!0(?:\.0+)?$)\d+(?:\.\d+)?$"))
    await expect(root.locator(".transcription.error")).to_have_count(0)
    await component_doc.step(
        "Плеер голосового сообщения",
        page=ui_kit_page.page,
        label_en="Voice message player",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Проверьте позицию воспроизведения",
        page=ui_kit_page.page,
        label_en="Check playback progress",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
