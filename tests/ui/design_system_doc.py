"""Генерация docs/scenarios/platform/ui-kit из Playwright L2 (@pytest.mark.ui_component)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import pytest
from playwright.async_api import Locator, Page

from tests.ui.scenario_doc import (
    GuideRecorder,
    await_screenshot_ready,
    build_screenshot_filename,
    normalize_segment,
    strip_optional,
)

_REPO_ROOT = Path(__file__).resolve().parents[2]
_DOCS_ROOT = _REPO_ROOT / "docs" / "scenarios" / "platform" / "ui-kit"


class ComponentPreview(Protocol):
    """Browser fixture shared by component guides."""

    @property
    def page(self) -> Page: ...

    @property
    def root_locator(self) -> Locator: ...

    async def load(self, component: str, variant: str) -> None: ...

    async def wait_rendered(self, timeout: int = 15_000) -> None: ...


@dataclass
class ComponentDocRecorder(GuideRecorder):
    """Публикует инструкцию по варианту компонента UI Kit."""

    docs_setting = "UI_KIT_DOCS"
    default_full_page = True
    component: str
    variant: str

    @classmethod
    def from_pytest_node(cls, node: pytest.Function) -> ComponentDocRecorder:
        marker = node.get_closest_marker("ui_component")
        if marker is None:
            raise ValueError("ComponentDocRecorder требует @pytest.mark.ui_component(...)")

        component = marker.kwargs.get("component")
        variant = marker.kwargs.get("variant")
        if not isinstance(component, str) or not component.startswith("platform-"):
            raise ValueError("ui_component marker requires component=platform-*")
        if not isinstance(variant, str) or not variant.strip():
            raise ValueError("ui_component marker requires variant=...")
        slug_text = strip_optional(marker.kwargs.get("doc_slug"))
        if slug_text is None:
            slug_text = component
        slug = normalize_segment(slug_text, "doc_slug")

        title = strip_optional(marker.kwargs.get("title"))
        description = strip_optional(marker.kwargs.get("description"))
        if title is None or description is None:
            raise ValueError("ui_component marker requires title and description")

        out_dir = _DOCS_ROOT / slug
        return cls(
            title=str(title),
            description=description,
            component=component,
            variant=variant.strip(),
            slug=slug,
            out_dir=out_dir,
            title_en=strip_optional(marker.kwargs.get("title_en")),
            description_en=strip_optional(marker.kwargs.get("description_en")),
        )

    async def screenshot(
        self,
        page: Page,
        *,
        full_page: bool = True,
        screenshot_name: str | None = None,
    ) -> None:
        if self.disabled():
            return
        step_no = len(self.steps)
        if step_no == 0:
            await self.step(
                "Preview",
                page=page,
                full_page=full_page,
                screenshot_name=screenshot_name,
            )
            return
        shot_dir = self._prepare_screenshot_output()
        last = self.steps[-1]
        fname = last.image_rel or build_screenshot_filename(
            self.slug,
            step_no,
            last.label,
            label_en=last.label_en,
            screenshot_name=screenshot_name,
        )
        await await_screenshot_ready(page)
        _ = await page.screenshot(path=str(shot_dir / fname), full_page=full_page)
        last.image_rel = fname

    def _render_readme(self, *, lang: str) -> str:
        if lang == "en":
            title = self.title_en or self.title
            intro = self.description_en or self.description or f"UI Kit component `{self.component}` variant `{self.variant}`."
            step_heading = "## Step"
        else:
            title = self.title
            intro = self.description or f"Компонент UI Kit `{self.component}`, variant `{self.variant}`."
            step_heading = "## Шаг"

        lines = [f"# {title}", "", intro, ""]
        details_present = any(step.details for step in self.steps)
        for index, step in enumerate(self.steps, start=1):
            label = step.label_en if lang == "en" and step.label_en else step.label
            if details_present:
                lines.append(f"{step_heading} {index}. {label}")
            elif index > 1:
                lines.append(f"## {label}")
            details = step.details_en if lang == "en" and step.details_en else step.details
            if details:
                lines.append("")
                lines.append(details)
            if step.image_rel:
                if lines[-1]:
                    lines.append("")
                lines.append(f"![Step {index}]({step.image_rel})")
            lines.append("")
        return "\n".join(lines).rstrip() + "\n"

    def finalize(self) -> None:
        if self.disabled():
            return
        if len(self.steps) < 2:
            raise ValueError(f"ComponentDocRecorder {self.slug}: minimum 2 steps required")
        has_shot = any(step.image_rel for step in self.steps)
        if not has_shot:
            raise ValueError(f"ComponentDocRecorder {self.slug}: minimum 1 screenshot required")
        self.out_dir.mkdir(parents=True, exist_ok=True)
        _ = (self.out_dir / "README.md").write_text(self._render_readme(lang="ru"), encoding="utf-8")
        _ = (self.out_dir / "README.en.md").write_text(self._render_readme(lang="en"), encoding="utf-8")
