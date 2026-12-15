"""Playwright L2 visual documentation for platform-variable-secret-policy."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-variable-secret-policy",
    variant="default",
    doc_slug="platform-variable-secret-policy",
    title="Политика секретов",
    title_en="Secret access",
    description="Права определяют, кто может использовать секрет в настройках.",
    description_en="Permissions determine who can use a secret in settings.",
)
@pytest.mark.asyncio
async def test_platform_variable_secret_policy_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-variable-secret-policy", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Политика секретов",
        page=ui_kit_page.page,
        label_en="Secret access",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Проверьте ограничения доступа",
        page=ui_kit_page.page,
        label_en="Review access restrictions",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
