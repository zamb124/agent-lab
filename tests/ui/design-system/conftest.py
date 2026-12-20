"""Playwright fixtures for UI Kit component playground."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
from playwright.async_api import Locator, Page, ViewportSize

from tests.ui.design_system_doc import ComponentDocRecorder
from tests.ui.doc_publication import stage_guide


def _variant_viewport(component: str, variant: str) -> ViewportSize | None:
    """Viewport варианта из manifest.yaml: mobile-only компоненты (top-bar,
    bottom-nav) видны только в узком viewport — это их документированное состояние.
    """
    import yaml  # noqa: PLC0415

    manifest_path = (
        __file__.rsplit("/", 2)[0]
        + f"/design-system/components/{component}/manifest.yaml"
    )
    try:
        with open(manifest_path, encoding="utf-8") as fh:
            data = yaml.safe_load(fh)
    except OSError:
        return None
    for item in (data or {}).get("variants") or []:
        if item.get("id") != variant:
            continue
        vp = item.get("viewport")
        if isinstance(vp, dict) and vp.get("width") and vp.get("height"):
            return {"width": int(vp["width"]), "height": int(vp["height"])}
    return None


class UiKitPage:
    def __init__(self, page: Page, *, base_url: str) -> None:
        self.page = page
        self._base_url = base_url.rstrip("/")
        self._component = ""
        self._variant = ""
        self._errors: list[str] = []
        page.on("pageerror", lambda error: self._errors.append(str(error)))

    async def load(self, component: str, variant: str) -> None:
        self._component = component
        self._variant = variant
        viewport = _variant_viewport(component, variant)
        if viewport is not None:
            await self.page.set_viewport_size(viewport)
        url = (
            f"{self._base_url}/frontend/design-system/preview"
            f"?component={component}&variant={variant}"
        )
        response = await self.page.goto(url, wait_until="domcontentloaded")
        assert response and response.ok, (url, response and response.status)
        await self.page.locator('[data-testid="ui-kit-root"]').wait_for(state="attached", timeout=30_000)

    async def wait_rendered(self, timeout: int = 15_000) -> None:
        """Компонент отрендерен: присоединён к DOM и его shadow root непуст.

        Overlay-компоненты (модалки, sheets) позиционируют содержимое fixed и
        имеют нулевую высоту хоста — видимость хоста не является признаком рендера.
        """
        root = self.root_locator
        await root.wait_for(state="attached", timeout=timeout)
        await self.page.wait_for_function(
            """(component) => {
                const el = document.querySelector(component);
                if (!el) return false;
                // A clock or counter can render plain text without an element wrapper.
                if (el.shadowRoot && (el.shadowRoot.childElementCount || el.shadowRoot.textContent.trim())) return true;
                if (el.childElementCount > 0) return true;
                // Стек-контейнеры (bottom-sheet-stack, modal-stack): sheets/modals
                // порталят себя в document.body — это и есть продукт контейнера,
                // а preview-страница рендерит ровно один компонент.
                const mount = document.getElementById('mount');
                for (const node of document.body.children) {
                    if (mount && mount.contains(node)) continue;
                    if (node.tagName && node.tagName.toLowerCase().startsWith('platform-')) return true;
                }
                return false;
            }""",
            arg=self._component,
            timeout=timeout,
        )

        await self.page.evaluate("document.fonts.ready")
        self.assert_no_errors()

    def assert_no_errors(self) -> None:
        assert not self._errors, (self._component, self._variant, self._errors)

    @property
    def root_locator(self) -> Locator:
        if not self._component:
            raise ValueError("UiKitPage.load(component, variant) must be called first")
        # Портальные компоненты (модалки, sheets) переносят себя в document.body
        # через data-portal при подключении — ищем по тегу во всём документе.
        return self.page.locator(self._component)


@pytest.fixture
def component_doc(request: pytest.FixtureRequest, tmp_path: Path) -> ComponentDocRecorder:
    rec = ComponentDocRecorder.from_pytest_node(request.node)
    stage_guide(request.node, tmp_path, rec)
    return rec


@pytest_asyncio.fixture
async def ui_kit_page(page: Page, frontend_service) -> AsyncIterator[UiKitPage]:
    _ = frontend_service
    port = int(os.getenv("UI_KIT_PREVIEW_PORT", "9004"))
    preview = UiKitPage(page, base_url=f"http://localhost:{port}")
    yield preview
    preview.assert_no_errors()
