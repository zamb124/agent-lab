"""Playwright L2 visual documentation for platform-deployment-version."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-deployment-version",
    variant="default",
    doc_slug="platform-deployment-version",
    title="Версия платформы",
    title_en="Platform version",
    description="Номер версии помогает сообщить поддержке, в какой сборке возникла ошибка.",
    description_en="Include the version in support requests to identify the affected build.",
)
@pytest.mark.asyncio
async def test_platform_deployment_version_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-deployment-version", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Версия платформы",
        page=ui_kit_page.page,
        label_en="Platform version",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Найдите номер сборки",
        page=ui_kit_page.page,
        label_en="Locate the build number",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
