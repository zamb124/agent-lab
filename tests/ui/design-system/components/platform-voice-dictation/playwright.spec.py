"""Playwright L2 visual documentation for platform-voice-dictation."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-voice-dictation",
    variant="default",
    doc_slug="platform-voice-dictation",
    title="Голосовой ввод",
    title_en="Voice input",
    description="Диктовка переводит речь в текст для дальнейшего редактирования.",
    description_en="Dictation turns speech into editable text.",
)
@pytest.mark.asyncio
async def test_platform_voice_dictation_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-voice-dictation", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Голосовой ввод",
        page=ui_kit_page.page,
        label_en="Voice input",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Проверьте распознанный текст",
        page=ui_kit_page.page,
        label_en="Review the transcription",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
