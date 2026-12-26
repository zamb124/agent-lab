"""Генерация пользовательской инструкции (Markdown + скриншоты) из UI E2E теста."""

from __future__ import annotations

import os
import re
import shutil
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import ClassVar

import pytest
from playwright.async_api import ElementHandle, Locator, Page

_REPO_ROOT = Path(__file__).resolve().parents[2]

# Основная готовность перед скриншотом не опирается на networkidle: WS держит соединение открытым.
_READY_MS = 30_000
_VISUAL_READY_MS = 12_000
_STABLE_LAYOUT_FRAMES = 6
# Lit-корни платформенных SPA в E2E (см. tests/ui/apps.py).
_SHELL_SELECTOR = "sync-app, networkle-app, rag-app, flows-app, frontend-app, office-app"
LOADING_SELECTOR = (
    "platform-spinner, "
    ".loading-container, "
    ".loading-spinner, "
    ".loading-state, "
    ".loading-overlay, "
    ".island-loading-overlay, "
    ".motion-skeleton, "
    ".skeleton, "
    "[aria-busy='true'], "
    "[data-loading='true'], "
    "platform-button[loading], "
    "glass-button[loading], "
    "[role='progressbar']"
)
_LOADING_SELECTOR = LOADING_SELECTOR
_FOCUS_OVERLAY_ID = "platform-scenario-focus-overlay"

# getComputedStyle(el).opacity не композирует предков. Закрытый Lara drawer
# (flow-ui-drawer .panel { opacity: 0 }) оставляет .skeleton с собственной opacity 1
# и ненулевым rect в viewport — без обхода предков screenshot helper висит 12s.
ELEMENT_IS_PAINTED_JS = """(el) => {
    const rect = el.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return false;
    if (rect.bottom < 0 || rect.right < 0) return false;
    if (rect.top > window.innerHeight || rect.left > window.innerWidth) return false;
    let node = el;
    while (node) {
        if (node.nodeType === 1) {
            const style = window.getComputedStyle(node);
            if (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') {
                return false;
            }
        }
        const parent = node.parentElement;
        if (parent) {
            node = parent;
            continue;
        }
        const root = node.getRootNode();
        if (root instanceof ShadowRoot && root.host) {
            node = root.host;
            continue;
        }
        break;
    }
    return true;
}"""


async def show_focus_overlay(page: Page, focus: Locator, step_no: int, label: str = "") -> None:
    count = await focus.count()
    if count != 1:
        raise ValueError(
            f"scenario.step: focus должен находить ровно один элемент, найдено {count}"
            f" (шаг {step_no} «{label}», focus={focus!r})"
        )
    target: Locator | ElementHandle = focus
    if not await focus.is_visible():
        # Overlay-компоненты (модалки, sheets) позиционируют содержимое fixed внутри
        # shadow root: хост нулевой высоты. Focus-рамка обводит первый видимый
        # shadow-потомок — документируемое содержимое компонента, а не точку монтирования.
        shadow_child = await focus.evaluate_handle(
            """(el) => {
                const painted = (node) => {
                    const rect = node.getBoundingClientRect();
                    if (rect.width <= 0 || rect.height <= 0) return false;
                    const style = window.getComputedStyle(node);
                    return style.display !== 'none' && style.visibility !== 'hidden';
                };
                if (el.shadowRoot) {
                    const queue = [...el.shadowRoot.children];
                    while (queue.length) {
                        const node = queue.shift();
                        if (!(node instanceof HTMLElement)) continue;
                        if (painted(node)) return node;
                        queue.push(...node.children);
                        // Композиции вида hover-card → popover: содержимое во вложенном shadow root.
                        if (node.shadowRoot) queue.push(...node.shadowRoot.children);
                    }
                }
                // Стек-контейнеры: sheets/modals порталят себя в document.body.
                const mount = document.getElementById('mount');
                for (const node of document.body.children) {
                    if (!(node instanceof HTMLElement)) continue;
                    if (mount && mount.contains(node)) continue;
                    if (!node.tagName.toLowerCase().startsWith('platform-')) continue;
                    if (painted(node)) return node;
                    if (node.shadowRoot) {
                        const inner = [...node.shadowRoot.querySelectorAll('*')];
                        for (const candidate of inner) {
                            if (candidate instanceof HTMLElement && painted(candidate)) return candidate;
                        }
                    }
                }
                return null;
            }"""
        )
        element = shadow_child.as_element() if shadow_child else None
        if element is None:
            raise ValueError("scenario.step: focus должен быть видимым")
        target = element
        if not await target.is_visible():
            raise ValueError("scenario.step: focus должен быть видимым")
    # Нативный scrollIntoView: playwright strict-вариант ждёт стабильности кадров,
    # чего нет у floating-ui popover'ов, и не умеет shadow DOM цепочки. Нативный
    # вызов мгновенен и корректен для любых элементов; fixed-позиция от него не зависит.
    # block: 'center' — документируемый элемент в центре видимой области, а не
    # прижатым к краю: 'nearest' оставлял полуобрезанные кнопки у края вьюпорта.
    await target.evaluate("(el) => el.scrollIntoView({ block: 'center', inline: 'nearest' })")
    box = await target.bounding_box()
    if box is None:
        raise ValueError("scenario.step: focus не имеет bounding box")
    overlay_handle = await page.evaluate_handle(
        """
        ({ overlayId, box, stepNo }) => {
            if (document.getElementById(overlayId)) {
                throw new Error(`scenario focus overlay ${overlayId} already exists`);
            }
            const left = Math.max(4, box.x - 6);
            const top = Math.max(4, box.y - 6);
            const right = Math.min(window.innerWidth - 4, box.x + box.width + 6);
            const bottom = Math.min(window.innerHeight - 4, box.y + box.height + 6);
            const overlay = document.createElement('div');
            overlay.id = overlayId;
            overlay.setAttribute('aria-hidden', 'true');
            Object.assign(overlay.style, {
                position: 'fixed',
                left: `${left}px`,
                top: `${top}px`,
                width: `${Math.max(1, right - left)}px`,
                height: `${Math.max(1, bottom - top)}px`,
                boxSizing: 'border-box',
                border: '2px solid var(--accent, #505CC7)',
                borderRadius: '12px',
                boxShadow: '0 0 0 2px var(--bg-primary, white), 0 3px 12px rgba(0, 0, 0, 0.14)',
                pointerEvents: 'none',
                zIndex: '2147483647',
            });
            const marker = document.createElement('span');
            marker.textContent = String(stepNo);
            // Keep the number outside the control, especially for scores and icon buttons.
            const size = 28;
            const margin = 4;
            const clamp = (v, limit) => Math.max(margin, Math.min(v, limit - size - margin));
            let x = right - size;
            let y = top - size;
            if (right + size + margin <= innerWidth) {
                x = right;
                y = top;
            } else if (left >= size + margin) {
                x = left - size;
                y = top;
            } else if (y < margin && bottom + size + margin <= innerHeight) {
                y = bottom;
            }
            Object.assign(marker.style, {
                position: 'fixed',
                left: `${clamp(x, innerWidth)}px`,
                top: `${clamp(y, innerHeight)}px`,
                display: 'grid',
                placeItems: 'center',
                boxSizing: 'border-box',
                width: `${size}px`,
                height: `${size}px`,
                border: '2px solid var(--bg-primary, white)',
                borderRadius: '50%',
                background: 'var(--accent, #505CC7)',
                color: 'var(--text-on-accent, white)',
                font: '700 14px/1 system-ui, sans-serif',
            });
            overlay.append(marker);
            document.documentElement.append(overlay);
        }
        """,
        {"overlayId": _FOCUS_OVERLAY_ID, "box": box, "stepNo": step_no},
    )
    await overlay_handle.dispose()


async def hide_focus_overlay(page: Page) -> None:
    overlay = page.locator(f"#{_FOCUS_OVERLAY_ID}")
    if await overlay.count() != 1:
        raise RuntimeError("scenario.step: focus overlay отсутствует при cleanup")
    remove_handle = await overlay.evaluate_handle("(element) => element.remove()")
    await remove_handle.dispose()
    if await overlay.count() != 0:
        raise RuntimeError("scenario.step: focus overlay не удалён")


async def _force_light_theme(page: Page) -> None:
    theme_handle = await page.evaluate_handle(
        """
        () => {
            try {
                window.localStorage.setItem('platform:core:theme', 'light');
            } catch (_) {}
            document.documentElement.removeAttribute('data-platform-theme-lock');
            document.documentElement.setAttribute('data-theme', 'light');
            const meta = document.querySelector('meta[name="theme-color"]');
            if (meta) meta.setAttribute('content', '#ffffff');
        }
        """
    )
    await theme_handle.dispose()


async def _await_fonts_ready(page: Page) -> None:
    _ = await page.wait_for_function(
        "() => !document.fonts || document.fonts.status === 'loaded'",
        timeout=_VISUAL_READY_MS,
    )


async def _await_visible_images_ready(page: Page) -> None:
    _ = await page.wait_for_function(
        """
        () => {
            const elements = [];
            const walk = (root) => {
                if (!root || !root.querySelectorAll) return;
                for (const el of root.querySelectorAll('*')) {
                    elements.push(el);
                    if (el.shadowRoot) walk(el.shadowRoot);
                }
            };
            const isPainted = """ + ELEMENT_IS_PAINTED_JS + """;

            walk(document);
            return elements
                .filter((el) => el instanceof HTMLImageElement && isPainted(el))
                .every((img) => img.complete && img.naturalWidth > 0);
        }
        """,
        timeout=_VISUAL_READY_MS,
    )


async def _await_no_blocking_loaders(page: Page) -> None:
    _ = await page.wait_for_function(
        """
        (selector) => {
            // UI Kit preview документирует компоненты, включая сами loader'ы:
            // там спиннер — содержимое, а не признак незавершённой загрузки.
            if (window.__UI_KIT_PREVIEW__) return true;
            const matches = [];
            const walk = (root) => {
                if (!root || !root.querySelectorAll) return;
                for (const el of root.querySelectorAll(selector)) matches.push(el);
                for (const el of root.querySelectorAll('*')) {
                    if (el.shadowRoot) walk(el.shadowRoot);
                }
            };
            const isPainted = """
        + ELEMENT_IS_PAINTED_JS
        + """;
            walk(document);
            return !matches.some(isPainted);
        }
        """,
        arg=_LOADING_SELECTOR,
        # Загрузка данных по realtime входит в готовность страницы. Шрифты
        # и стабилизация уже загруженной вёрстки имеют отдельный бюджет.
        timeout=_READY_MS,
    )


async def _await_stable_layout(page: Page) -> None:
    _ = await page.wait_for_function(
        """
        ([shellSelector, frames]) => new Promise((resolve) => {
            let last = '';
            let stableFrames = 0;

            const snapshot = () => {
                const shell = document.querySelector(shellSelector) || document.body;
                const rect = shell.getBoundingClientRect();
                const doc = document.documentElement;
                return [
                    Math.round(rect.width),
                    Math.round(rect.height),
                    Math.round(rect.top),
                    Math.round(rect.left),
                    Math.round(doc.scrollWidth),
                    Math.round(doc.scrollHeight),
                    Math.round(document.body.scrollWidth),
                    Math.round(document.body.scrollHeight),
                    document.body.innerText.length,
                ].join(':');
            };

            const tick = () => {
                const current = snapshot();
                if (current === last) {
                    stableFrames += 1;
                } else {
                    stableFrames = 0;
                    last = current;
                }
                if (stableFrames >= frames) {
                    resolve(true);
                    return;
                }
                requestAnimationFrame(tick);
            };

            requestAnimationFrame(tick);
        })
        """,
        arg=[_SHELL_SELECTOR, _STABLE_LAYOUT_FRAMES],
        timeout=_VISUAL_READY_MS,
    )


async def _await_page_ready(page: Page) -> None:
    """Дождаться DOM, SPA-shell и визуальной стабильности перед снимком инструкции."""
    await page.wait_for_load_state("domcontentloaded", timeout=_READY_MS)
    _ = await page.wait_for_function(
        "() => document.readyState === 'complete'",
        timeout=_READY_MS,
    )
    root = page.locator(_SHELL_SELECTOR)
    if await root.count() > 0:
        await root.first.wait_for(state="visible", timeout=_READY_MS)
    await _await_fonts_ready(page)
    await _await_visible_images_ready(page)
    await _await_no_blocking_loaders(page)
    await _await_stable_layout(page)


async def await_screenshot_ready(page: Page, *, preserve_theme: bool = False) -> None:
    if not preserve_theme:
        await _force_light_theme(page)
    await _await_page_ready(page)
    if not preserve_theme:
        await _force_light_theme(page)
    await _await_stable_layout(page)


_DOCS_SCENARIOS = _REPO_ROOT / "docs" / "scenarios"

# Папка по умолчанию при отсутствии tag: docs/scenarios/<service>/general/<slug>/
DEFAULT_SCENARIO_TAG = "general"

_SEGMENT_RE = re.compile(r"^[a-z][a-z0-9_\-]{0,63}$")


def _slug_from_node(node_id: str) -> str:
    """Уникальная папка теста: файл + имя теста (без коллизий)."""
    if "::" in node_id:
        file_part, name = node_id.split("::", 1)
        stem = Path(file_part).stem
        safe = re.sub(r"[^\w\-]+", "_", f"{stem}__{name}", flags=re.UNICODE)
        return safe.strip("_")
    return re.sub(r"[^\w\-]+", "_", node_id, flags=re.UNICODE).strip("_")


def normalize_segment(name: str, field: str) -> str:
    s = (name or "").strip().lower()
    if not s:
        raise ValueError(f"pytest.mark.scenario: пустой {field}")
    if not _SEGMENT_RE.match(s):
        raise ValueError(
            f"pytest.mark.scenario: {field}={name!r} — допустимы латиница, цифры, _, - (сегмент пути docs/scenarios)"
        )
    return s


def strip_optional(s: object | None) -> str | None:
    if s is None:
        return None
    t = str(s).strip()
    return t or None


_SCREENSHOT_SEMANTIC_MAX_LENGTH = 64
_SCREENSHOT_TRAILING_STOP_WORDS = {
    "a",
    "an",
    "and",
    "at",
    "do",
    "dlya",
    "for",
    "from",
    "i",
    "in",
    "iz",
    "k",
    "ko",
    "na",
    "o",
    "ob",
    "of",
    "on",
    "or",
    "ot",
    "po",
    "s",
    "so",
    "the",
    "to",
    "v",
    "vo",
    "with",
}
_CYRILLIC_TO_LATIN = str.maketrans(
    {
        "а": "a",
        "б": "b",
        "в": "v",
        "г": "g",
        "д": "d",
        "е": "e",
        "ё": "yo",
        "ж": "zh",
        "з": "z",
        "и": "i",
        "й": "y",
        "к": "k",
        "л": "l",
        "м": "m",
        "н": "n",
        "о": "o",
        "п": "p",
        "р": "r",
        "с": "s",
        "т": "t",
        "у": "u",
        "ф": "f",
        "х": "kh",
        "ц": "ts",
        "ч": "ch",
        "ш": "sh",
        "щ": "shch",
        "ъ": "",
        "ы": "y",
        "ь": "",
        "э": "e",
        "ю": "yu",
        "я": "ya",
    }
)


def _screenshot_semantic_slug(value: str) -> str:
    transliterated = value.strip().lower().translate(_CYRILLIC_TO_LATIN)
    ascii_text = (
        unicodedata.normalize("NFKD", transliterated)
        .encode("ascii", "ignore")
        .decode("ascii")
    )
    tokens: list[str] = re.findall(r"[a-z0-9]+", ascii_text)
    selected: list[str] = []
    for token in tokens:
        candidate = "-".join([*selected, token])
        if len(candidate) > _SCREENSHOT_SEMANTIC_MAX_LENGTH:
            if not selected:
                selected.append(token[:_SCREENSHOT_SEMANTIC_MAX_LENGTH])
            break
        selected.append(token)
    while len(selected) > 1 and selected[-1] in _SCREENSHOT_TRAILING_STOP_WORDS:
        _ = selected.pop()
    return "-".join(selected)


def build_screenshot_filename(
    instruction_slug: str,
    step_no: int,
    label: str,
    *,
    label_en: str | None = None,
    screenshot_name: str | None = None,
) -> str:
    """Собрать стабильное имя `<instruction>--<NN>-<meaning>.png`."""
    explicit_name = strip_optional(screenshot_name)
    if screenshot_name is not None and explicit_name is None:
        raise ValueError("scenario.step: screenshot_name не может быть пустым")
    source = explicit_name or strip_optional(label_en) or strip_optional(label)
    if source is None:
        raise ValueError("scenario.step: для скриншота нужен непустой label или screenshot_name")
    semantic_slug = _screenshot_semantic_slug(source)
    if not semantic_slug:
        requirement = "scenario.step: screenshot_name/label должен содержать понятное имя"
        raise ValueError(
            f"{requirement} латиницей, кириллицей или цифрами"
        )
    return f"{instruction_slug}--{step_no:02d}-{semantic_slug}.png"


def prepare_flat_screenshot_output(out_dir: Path, instruction_slug: str) -> Path:
    """Удалить legacy-папку и старые PNG инструкции, затем вернуть каталог README."""
    out_dir.mkdir(parents=True, exist_ok=True)
    legacy_dir = out_dir / "screenshots"
    if legacy_dir.is_dir():
        shutil.rmtree(legacy_dir)
    elif legacy_dir.exists():
        legacy_dir.unlink()
    for stale_image in out_dir.glob(f"{instruction_slug}--*.png"):
        stale_image.unlink()
    return out_dir


@dataclass
class _StepRecord:
    label: str
    label_en: str | None
    details: str | None
    details_en: str | None
    image_rel: str | None


@dataclass(kw_only=True)
class GuideRecorder:
    """Shared step order, screenshot lifecycle and bilingual metadata."""

    title: str
    description: str
    slug: str
    out_dir: Path
    title_en: str | None = None
    description_en: str | None = None
    steps: list[_StepRecord] = field(default_factory=list)
    _screenshots_prepared: bool = field(default=False, init=False, repr=False)
    docs_setting: ClassVar[str]
    default_full_page: ClassVar[bool]

    def disabled(self) -> bool:
        v = os.environ.get(self.docs_setting, "").strip().lower()
        return v in ("0", "false", "no", "off")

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
        full_page: bool | None = None,
        label_en: str | None = None,
        screenshot_name: str | None = None,
        details: str | None = None,
        details_en: str | None = None,
        preserve_theme: bool = False,
        wait_for_toasts: bool = False,
        focus: Locator | None = None,
    ) -> None:
        """Фиксирует шаг; при переданном page ждёт готовность UI и делает скриншот.

        preserve_theme=True не светлит DOM перед кадром — для шагов, где
        демонстрируется сама тёмная тема. wait_for_toasts ждёт исчезновения
        уведомлений, если они закрывают поля инструкции.
        """
        if full_page is None:
            full_page = self.default_full_page
        if focus is not None and full_page:
            raise ValueError("focus нельзя сочетать с full_page")
        rel: str | None = None
        le = strip_optional(label_en)
        if page is not None and not self.disabled():
            n = len(self.steps) + 1
            shot_dir = self._prepare_screenshot_output()
            fname = build_screenshot_filename(
                self.slug,
                n,
                label,
                label_en=le,
                screenshot_name=screenshot_name,
            )
            await await_screenshot_ready(page, preserve_theme=preserve_theme)
            if wait_for_toasts:
                await page.locator("glass-toast:visible").first.wait_for(state="hidden", timeout=_VISUAL_READY_MS)
            if focus is not None:
                await show_focus_overlay(page, focus, n, label)
            try:
                _ = await page.screenshot(
                    path=str(shot_dir / fname),
                    full_page=full_page,
                    animations="disabled",
                    caret="hide",
                )
            finally:
                if focus is not None:
                    await hide_focus_overlay(page)
            rel = fname
        self.steps.append(
            _StepRecord(
                label=label,
                label_en=le,
                details=strip_optional(details),
                details_en=strip_optional(details_en),
                image_rel=rel,
            )
        )


@dataclass
class ScenarioRecorder(GuideRecorder):
    """Публикует инструкцию по сценарию сервиса."""

    docs_setting = "UI_SCENARIO_DOCS"
    default_full_page = False
    service: str
    tag: str

    @classmethod
    def from_pytest_node(cls, node: pytest.Function) -> ScenarioRecorder:
        m = node.get_closest_marker("scenario")
        if m is None:
            raise ValueError("ScenarioRecorder требует @pytest.mark.scenario(...) на тесте")

        service_text = strip_optional(m.kwargs.get("service"))
        if service_text is None:
            raise ValueError(
                'Укажите сервис: @pytest.mark.scenario(service="sync", ...); допустим сегмент пути из taxonomy'
            )
        service = normalize_segment(service_text, "service")

        tag_text = strip_optional(m.kwargs.get("tag"))
        if tag_text is None:
            tag = DEFAULT_SCENARIO_TAG
        else:
            tag = normalize_segment(tag_text, "tag")

        title = strip_optional(m.kwargs.get("title"))
        description_value = strip_optional(m.kwargs.get("description"))
        title_en = strip_optional(m.kwargs.get("title_en"))
        description_en = strip_optional(m.kwargs.get("description_en"))

        if title is None:
            raise ValueError("scenario marker требует title")
        if description_value is None:
            raise ValueError("scenario marker требует description")
        if title_en is None:
            raise ValueError("scenario marker требует title_en")
        if description_en is None:
            raise ValueError("scenario marker требует description_en")

        doc_slug = strip_optional(m.kwargs.get("doc_slug"))
        if doc_slug is not None:
            slug = normalize_segment(doc_slug, "doc_slug")
        else:
            slug = _slug_from_node(node.nodeid)
        out_dir = _DOCS_SCENARIOS / service / tag / slug

        return cls(
            title=title,
            description=description_value,
            title_en=title_en,
            description_en=description_en,
            service=service,
            tag=tag,
            slug=slug,
            out_dir=out_dir,
        )

    def finalize(self) -> None:
        if self.disabled():
            return
        # Неполный прогон (failed E2E) не должен затирать готовую инструкцию.
        if len(self.steps) < 2:
            return
        self.out_dir.mkdir(parents=True, exist_ok=True)
        lines: list[str] = [
            f"# {self.title}",
            "",
        ]
        if self.description:
            lines.extend([self.description, ""])
        for i, s in enumerate(self.steps, start=1):
            lines.append(f"## Шаг {i}. {s.label}")
            lines.append("")
            if s.details:
                lines.extend([s.details.strip(), ""])
            if s.image_rel:
                lines.append(f"![{s.label}]({s.image_rel})")
                lines.append("")
        readme = self.out_dir / "README.md"
        _ = readme.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")

        en_title = self.title_en or self.title
        en_description = self.description_en if self.description_en is not None else self.description
        en_lines: list[str] = [
            f"# {en_title}",
            "",
        ]
        if en_description:
            en_lines.extend([en_description, ""])
        for i, s in enumerate(self.steps, start=1):
            step_label = s.label_en if s.label_en is not None else s.label
            en_lines.append(f"## Step {i}. {step_label}")
            en_lines.append("")
            step_details = s.details_en if s.details_en is not None else s.details
            if step_details:
                en_lines.extend([step_details.strip(), ""])
            if s.image_rel:
                en_lines.append(f"![{step_label}]({s.image_rel})")
                en_lines.append("")
        _ = (self.out_dir / "README.en.md").write_text(
            "\n".join(en_lines).rstrip() + "\n",
            encoding="utf-8",
        )
