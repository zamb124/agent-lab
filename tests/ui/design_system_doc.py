"""Генерация docs/scenarios/platform/ui-kit из Playwright L2 (@pytest.mark.ui_component)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

import pytest
from playwright.async_api import Locator, Page

from tests.ui.scenario_doc import (
    await_screenshot_ready,
    build_screenshot_filename,
    hide_focus_overlay,
    normalize_segment,
    prepare_flat_screenshot_output,
    show_focus_overlay,
    strip_optional,
)

_REPO_ROOT = Path(__file__).resolve().parents[2]
_DOCS_ROOT = _REPO_ROOT / "docs" / "scenarios" / "platform" / "ui-kit"
_ENV_DISABLE = "UI_KIT_DOCS"


class ComponentPreview(Protocol):
    """Browser fixture shared by component guides."""

    @property
    def page(self) -> Page: ...

    @property
    def root_locator(self) -> Locator: ...

    async def load(self, component: str, variant: str) -> None: ...

    async def wait_rendered(self, timeout: int = 15_000) -> None: ...


@dataclass
class _StepRecord:
    label: str
    label_en: str | None
    details: str | None
    details_en: str | None
    image_rel: str | None


@dataclass
class ComponentDocRecorder:
    """Пишет docs/scenarios/platform/ui-kit/<doc_slug>/ из Playwright ui_component тестов."""

    title: str
    description: str
    component: str
    variant: str
    slug: str
    out_dir: Path
    title_en: str | None = None
    description_en: str | None = None
    steps: list[_StepRecord] = field(default_factory=list)
    _screenshots_prepared: bool = field(default=False, init=False, repr=False)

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

    def disabled(self) -> bool:
        value = os.environ.get(_ENV_DISABLE, "").strip().lower()
        return value in ("0", "false", "no", "off")

    def _prepare_screenshot_output(self) -> Path:
        if not self._screenshots_prepared:
            self._screenshots_prepared = True
            return prepare_flat_screenshot_output(self.out_dir, self.slug)
        self.out_dir.mkdir(parents=True, exist_ok=True)
        return self.out_dir

    async def step(
        self,
        label: str,
        page: Page | None = None,
        *,
        full_page: bool = True,
        label_en: str | None = None,
        screenshot_name: str | None = None,
        details: str | None = None,
        details_en: str | None = None,
        focus: Locator | None = None,
    ) -> None:
        if focus is not None and full_page:
            raise ValueError("component_doc.step: focus несовместим с full_page")
        rel: str | None = None
        if page is not None and not self.disabled():
            step_no = len(self.steps) + 1
            shot_dir = self._prepare_screenshot_output()
            fname = build_screenshot_filename(
                self.slug,
                step_no,
                label,
                label_en=label_en,
                screenshot_name=screenshot_name,
            )
            await await_screenshot_ready(page)
            if focus is not None:
                await show_focus_overlay(page, focus, step_no)
            try:
                _ = await page.screenshot(path=str(shot_dir / fname), full_page=full_page)
            finally:
                if focus is not None:
                    await hide_focus_overlay(page)
            rel = fname
        self.steps.append(
            _StepRecord(
                label=label,
                label_en=label_en,
                details=details,
                details_en=details_en,
                image_rel=rel,
            )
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
        if last.image_rel is None:
            self.steps[-1] = _StepRecord(
                label=last.label,
                label_en=last.label_en,
                details=last.details,
                details_en=last.details_en,
                image_rel=fname,
            )

    def _render_readme(self, *, lang: str) -> str:
        if lang == "en":
            title = self.title_en or self.title
            intro = self.description_en or self.description or f"UI Kit component `{self.component}` variant `{self.variant}`."
            step_heading = "## Step"
        else:
            title = self.title
            intro = self.description or f"Компонент UI Kit `{self.component}`, variant `{self.variant}`."
            step_heading = "## Шаг"

        lines = [f"# {title}", "", intro, "", f"**Component:** `{self.component}`  ", f"**Variant:** `{self.variant}`", ""]
        for index, step in enumerate(self.steps, start=1):
            label = step.label_en if lang == "en" and step.label_en else step.label
            lines.append(f"{step_heading} {index}. {label}")
            details = step.details_en if lang == "en" and step.details_en else step.details
            if details:
                lines.append("")
                lines.append(details)
            if step.image_rel:
                lines.append("")
                lines.append(f"![Step {index}]({step.image_rel})")
            lines.append("")
        lines.extend(
            [
                "## Run tests locally",
                "",
                "```bash",
                f"npm run test:ui-components -- --files tests/ui/design-system/components/{self.component}/contract.spec.ts",
                f"uv run pytest tests/ui/design-system/components/{self.component}/playwright.spec.py -v",
                "make ui-doc",
                "```",
                "",
            ]
        )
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
