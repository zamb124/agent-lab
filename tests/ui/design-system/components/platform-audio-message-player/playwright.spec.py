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
    description="Голосовые сообщения в чате можно слушать прямо на месте: кнопка воспроизведения, полоса прогресса и расшифровка — как в привычных мессенджерах.",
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
        "Откройте вариант default",
        page=ui_kit_page.page,
        label_en="Open the default variant",
        screenshot_name="default-visible",
        focus=None,
        details=(
            "Здесь компонент показан так, как он выглядит в приложении. "
            "Посмотрите на его состояние — это то, что увидит пользователь."
        ),
        details_en=(
            "The component is shown exactly as it appears in the application. "
            "Look at its state — this is what the user sees."
        ),
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Проверьте визуальный результат",
        page=ui_kit_page.page,
        label_en="Verify the visual result",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
        details=(
            "Снимок фиксирует, как компонент выглядит на самом деле — "
            "по нему удобно проверить, что всё на своих местах."
        ),
        details_en=(
            "The screenshot captures how the component actually looks — "
            "use it to check that everything is in place."
        ),
    )
