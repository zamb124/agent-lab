"""Playwright L2 visual documentation for platform-document-media-viewer."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-document-media-viewer",
    variant="default",
    doc_slug="platform-document-media-viewer",
    title="Просмотр видео и аудио",
    title_en="Media player",
    description="Встроенный проигрыватель открывает видео и аудиозаписи.",
    description_en="Use the player to watch a video or listen to a recording.",
)
@pytest.mark.asyncio
async def test_platform_document_media_viewer_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-document-media-viewer", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await root.locator("audio").evaluate(
        """audio => new Promise((resolve, reject) => {
            if (audio.error) return reject(new Error(audio.error.message));
            if (audio.readyState >= 1) return resolve();
            audio.addEventListener('loadedmetadata', resolve, {once: true});
            audio.addEventListener('error', () => reject(new Error(audio.error.message)), {once: true});
        })"""
    )
    await component_doc.step(
        "Просмотр видео и аудио",
        page=ui_kit_page.page,
        label_en="Media player",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Найдите элементы воспроизведения",
        page=ui_kit_page.page,
        label_en="Locate the playback controls",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
