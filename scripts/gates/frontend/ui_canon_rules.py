"""UI canon rules — единый источник сигнатур «отсебятины» для гейта и отчёта.

Каждое правило: regex по содержимому `.js`/`.ts` файлов в скоупе + метаданные
замены. `severity`:
  - `hard` — ratchet-счётчик (`ui_canon_baseline.json`), рост = FAIL; цель 0.
  - `soft` — только отчёт `report_ui_kostyli.py` (очередь рекурсивного цикла),
    сигнал шумный — перед hard-статусом нужен точный детектор.

Scope-строки: `apps` = apps/*/ui/**; `lib` = core/frontend/static/lib/**;
`tests` = tests/frontend_core/**, tests/ui/**.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import Literal

from scripts.gates.frontend.ui_radii import (
    PUBLIC_STYLES,
    RADIUS_PATTERN,
    TOKEN_FILE,
    radius_findings,
    radius_scale,
)
from scripts.gates.kit import REPO_ROOT, source_files

Severity = Literal["hard", "soft"]

UI_SCOPES: dict[str, tuple[str, ...]] = {
    "apps": ("apps",),
    "lib": ("core/frontend/static/lib",),
    "tests": ("tests/frontend_core", "tests/ui"),
}

_SKIP_PARTS = frozenset({"vendor", "node_modules", "ui-dist", "embed-dist", "desktop", "__pycache__", "dist"})


@dataclass(frozen=True)
class UiCanonRule:
    rule_id: str
    pattern: str
    scopes: tuple[str, ...]
    severity: Severity
    fix: str
    path_exclude: str | None = None
    path_include: str | None = None
    kind: Literal["content", "file"] = "content"
    # Файлы embed-замыкания (внешние сайты без import-map) освобождены от
    # правила. Сейчас ни одно правило не пользуется — npm-канон един для всех.
    exempt_in_embed_closure: bool = False
    # Сканировать код без // и /* */ комментариев (для правил про разметку,
    # где упоминание класса в комментарии — ложное срабатывание).
    strip_comments: bool = False
    # Вырезать содержимое строковых литералов, сохраняя переводы строк.
    # Пример кода внутри шаблонной строки — не вызов console.
    strip_strings: bool = False
    # Искать по всему тексту файла (нужно для тегов, чьи атрибуты живут
    # на нескольких строках — lookahead до `>` не работает построчно).
    multiline: bool = False


FIELD_RULE_IDS = frozenset({"raw_controls", "control_tokens", "field_contract", "tag_field_owner"})
STRICT_UI_RULE_IDS = FIELD_RULE_IDS | {
    "raw_indicators", "css_colors", "css_duplicates", "css_radii", "icon_button_shape", "css_undefined_tokens", "accent_contrast", "page_header_layout",
}

# Skip Lit event arrows and generic event arguments while scanning a start tag.
_FIELD_ATTRS = r"(?:[^<>]|(?<==)>|<[\w\s{},:|.\[\]]+>)*?"
_FIELD_TYPES = "string|text|number|integer|boolean|date|datetime|enum|array|object|external_refs"


_ACCENT_BG = r"(?<![-\w])background(?:-color)?\s*:\s*var\(--accent\)(?=\s*[;}\x60])"
_UNPAIRED_TEXT = r"(?<![-\w])color\s*:\s*(?:white|#fff(?:fff)?|var\(--(?:text-primary|text-inverse|platform-btn-primary-text)\))(?=\s*[;}\x60])"


RULES: tuple[UiCanonRule, ...] = (
    UiCanonRule(
        "page_header_layout",
        r"""<platform-breadcrumbs\b[^>]*></platform-breadcrumbs>\s*(?:</div>\s*)?(?:<div[^>]*>\s*)?<page-header\b"""
        + r"""|<platform-island\b|<platform-service-sidebar\b[^>]*?\s(?:collapsed-)?width\s*="""
        + r"""|<page-header\b[^>]*\bactions-overflow\s*="""
        + r"""|(?:--page-header-action-size|--island-[\w-]+|--(?:service-)?sidebar-(?:collapsed-)?width|--sidebar-logo-text-[\w-]+|--page-section-gap|--page-card-gap)\s*:"""
        + r"""|\bslot=["']overflow["']""",
        ("apps",),
        "hard",
        "Островом, шапкой, крошками, переносом действий в меню и отступами страницы управляет Core UI Kit",
        multiline=True,
        strip_comments=True,
    ),
    UiCanonRule(
        "accent_contrast",
        rf"(?i){_ACCENT_BG}[^{{}}\x60]*?{_UNPAIRED_TEXT}|{_UNPAIRED_TEXT}[^{{}}\x60]*?{_ACCENT_BG}",
        ("apps", "lib"),
        "hard",
        "На фоне --accent использовать --text-on-accent",
        multiline=True,
        strip_comments=True,
    ),
    UiCanonRule(
        "ui_js_files",
        r"\A",
        ("apps", "lib", "tests"),
        "hard",
        "Конвертировать в .ts (strict) — frontend-engineer, recipes.md § 16",
        kind="file",
        path_exclude=r"\.(ts|mjs)$",
    ),
    UiCanonRule(
        "fetch_outside_events",
        r"\bfetch\(|\bhttpRequest\(",
        ("apps",),
        "hard",
        "Фабрика (useOp/useResource/…) — HTTP/WS вне events/factories|effects|resources запрещён",
        path_exclude=r"/events/(factories|effects|resources)/",
    ),
    UiCanonRule(
        "window_dialogs",
        r"\bwindow\.(confirm|alert|prompt)\(|(?<![.\w])(confirm|prompt)\(|(?<![.\w'\"])\balert\(",
        ("apps", "lib"),
        "hard",
        "platformConfirm/platformPrompt из platform-confirm-modal; результат — toast()",
        # platform-confirm-modal — сам примитив; flow-ui/blocks — методы
        # грамматики блоков (alert(block, ctx)), не window.alert.
        path_exclude=r"platform-confirm-modal|flow-ui/blocks/",
    ),
    UiCanonRule(
        "createelement_modal",
        r"document\.createElement\([^)]*-modal|appendChild\([^)]*modal",
        ("apps",),
        "hard",
        "this.openModal(Kind, props) — модалку открывает только стек",
    ),
    UiCanonRule(
        "localstorage_raw",
        r"\blocalStorage\.(getItem|setItem|removeItem)\(",
        ("apps", "lib"),
        "hard",
        "platformStorageKey(...) + обёртки utils — прямой ключ запрещён",
        path_exclude=r"platform-storage|storage-keys|storage\.effect|native-app-shell|pwa\.effect|platform-brand",
    ),
    UiCanonRule(
        "vendored_lit_path",
        r"from\s+['\"][^'\"]*assets/js/lit/",
        ("apps", "lib", "tests"),
        "hard",
        "from 'lit' / 'lit/directives/*' — vendored-путь дублирует модули",
    ),
    UiCanonRule(
        "vendored_dep_path",
        r"from\s+['\"][^'\"]*assets/js/(marked|centrifuge)/",
        ("apps", "lib", "tests"),
        "hard",
        "from 'marked' / 'centrifuge' — npm-пакет, не vendored-путь",
    ),
    UiCanonRule(
        "extends_native",
        r"extends\s+(LitElement|HTMLElement)\b",
        ("apps",),
        "hard",
        "extends PlatformElement/PlatformPage/PlatformModal — LitElement/HTMLElement напрямую запрещены",
    ),
    UiCanonRule(
        "custom_primitive",
        # Только «чистые» UI-примитивы: modal/tabs/menu/table — канонические
        # kind-регистрации или доменные имена (flows-x-modal — не нарушение).
        r"customElements\.define\(\s*['\"][\w-]*(dropdown|tooltip|popover|dialog|checkbox|radio|switch|slider|toast|spinner|skeleton|badge|avatar|chip)[\w-]*['\"]",
        ("apps",),
        "hard",
        "Примитив — только в core UI Kit (lib/components); в apps — композиция kit",
    ),
    UiCanonRule(
        "raw_controls",
        rf"""(?i)<input(?=[\s>/])(?={_FIELD_ATTRS}\s\.?type\s*=\s*(?:["']file["']|file(?=[\s/>])))"""
        + rf"""|<input(?=[\s>/])(?!{_FIELD_ATTRS}\stype\s*=\s*["'](?:hidden|range|color|checkbox|radio|search)["'])"""
        + rf"""(?!{_FIELD_ATTRS}\sdata-canon=["'](?:composer|mention|inline-edit|combobox|scanner)["'])"""
        + rf"""|<textarea(?=[\s>/])(?!{_FIELD_ATTRS}\sdata-canon=["'](?:composer|mention|inline-edit|combobox)["'])"""
        + rf"""|<select(?=[\s>/])(?!{_FIELD_ATTRS}\sdata-canon=["']combobox["'])""",
        ("apps",),
        "hard",
        "<platform-field> — сырой тег только по whitelist ui_fields.mdc",
        multiline=True,
    ),
    UiCanonRule(
        "control_tokens",
        r"""user-scalable\s*=\s*no|maximum-scale\s*=\s*1(?:\.0)?\b|--(?:field-pill|platform-btn|platform-button|btn|button|control|platform-date-picker)-[\w-]+\s*:|\.setProperty\(\s*['"]--(?:field-pill|platform-btn|platform-button|btn|button|control|platform-date-picker)-""",
        ("apps",),
        "hard",
        "Плотность и вариант задаёт UI Kit, ограничивать масштаб страницы запрещено",
        multiline=True,
    ),
    UiCanonRule(
        "tag_field_owner",
        r"(?i)<tag-input(?=[\s>/])",
        ("apps", "lib"),
        "hard",
        'Для тегов используй <platform-field type="array">. Редактор принадлежит platform-field-array.',
        path_exclude=r"^core/frontend/static/lib/components/fields/platform-field-array\.ts$",
        strip_comments=True,
        multiline=True,
    ),
    UiCanonRule(
        "field_contract",
        rf"""<platform-switch(?=[\s>])(?!{_FIELD_ATTRS}\s(?:\.?label|aria-label|\.ariaLabel)\s*=)"""
        + rf"""|<platform-field(?=\s)(?:{_FIELD_ATTRS}\s(?:\.enumConfig|@value-changed)\s*="""
        + rf"""|{_FIELD_ATTRS}\s\.?type\s*=\s*["'](?!(?:{_FIELD_TYPES})["'])"""
        + rf"""|{_FIELD_ATTRS}\s\.?mode\s*=\s*["'](?!(?:edit|view)["'])"""
        + rf"""|{_FIELD_ATTRS}\sinput-type\s*=\s*["'](?!(?:text|email|password|url|tel|search)["'])"""
        + rf"""|(?!{_FIELD_ATTRS}\s\.?mode\s*=){_FIELD_ATTRS}\s@change\s*=)""",
        ("apps", "lib"),
        "hard",
        "Для switch нужна подпись, для поля с @change нужен mode, вид строки задаётся input-type, выбор через .config",
        multiline=True,
    ),
    UiCanonRule(
        "manual_pill",
        # В сервисах запрещён собственный контейнер поля.
        # Части внутри shell (field-pill-input, field-pill-file-ref-*, …) — легитимные shared-классы.
        r"""field-pill(?:-float\b|--[\w-]+|(?=[\s"'`}]))""",
        ("apps",),
        "hard",
        "platform-field-shell / platform-field — ручная pill-разметка запрещена",
        strip_comments=True,
    ),
    UiCanonRule(
        "raw_dispatch_events",
        # Только события, у которых есть helper базы (toast/openModal/navigate/…).
        # Доменный dispatch(CoreEvents.X) без хелпера — канон контракта событий.
        r"\.dispatch\(CoreEvents\.(UI_TOAST_SHOW|UI_MODAL_OPEN|UI_MODAL_CLOSE|UI_SIDEBAR_\w+|UI_BOTTOM_SHEET_\w+|UI_CLIPBOARD_\w+|ROUTER_NAVIGATE_REQUESTED|THEME_SET_REQUESTED|I18N_LOCALE_REQUESTED|AUTH_COMPANY_SWITCH_REQUESTED)\b",
        ("apps",),
        "hard",
        "helpers базы (this.toast/navigate/openModal/…) — прямой dispatch запрещён в apps",
        path_exclude=r"/events/|bridge",
    ),
    UiCanonRule(
        "window_custom_event",
        r"window\.dispatchEvent\(new CustomEvent",
        ("apps", "lib"),
        "hard",
        "EventBus/фабрики — window.dispatchEvent запрещён",
    ),
    UiCanonRule(
        "css_undefined_tokens",
        r"var\(\s*(--[\w-]+)\s*\)",
        ("apps", "lib"),
        "hard",
        "Использовать объявленный CSS-токен или явный fallback для внешнего значения",
    ),
    UiCanonRule(
        "css_duplicates",
        r"\{([^{}]+)\}",
        ("apps",),
        "hard",
        "Вынести повторяющийся блок оформления в общий стиль или компонент",
        path_include=r"^apps/[^/]+/ui/",
        multiline=True,
    ),
    UiCanonRule(
        "icon_button_shape",
        rf"(?:<platform-button\b(?!{_FIELD_ATTRS}\s[?]?icon-only\b){_FIELD_ATTRS}>"
        + rf"|<button\b{_FIELD_ATTRS}\sclass=\"btn btn-(?:primary|secondary|ghost|danger)(?![^\"]*\bicon-only\b)[^\"]*\"{_FIELD_ATTRS}>)"
        + rf"\s*<platform-icon\b{_FIELD_ATTRS}>\s*</platform-icon>\s*</(?:platform-button|button)>",
        ("apps", "lib"),
        "hard",
        "Кнопка с единственной иконкой требует icon-only",
        multiline=True,
        strip_comments=True,
    ),
    UiCanonRule(
        "raw_indicators",
        r"(?i)<(?:meter|progress)(?=[\s>/])",
        ("apps", "lib"),
        "hard",
        "Для шкал используйте renderMeter или renderProgress и progressStyles из components/progress.ts",
        strip_comments=True,
    ),
    UiCanonRule(
        "css_radii",
        RADIUS_PATTERN,
        ("apps", "lib"),
        "hard",
        "Используйте токены радиуса и размера команды из tokens.css по роли элемента",
        path_include=r"^(?:apps/[^/]+/ui/|core/frontend/|docs/assets/|mobile/scripts/|scripts/|(?:apps|core)/.*\.(?:py|json)$)",
        multiline=True,
    ),
    UiCanonRule(
        "css_colors",
        r"#[\da-fA-F]{3,8}\b|rgba?\(\s*\d",
        ("apps",),
        "hard",
        "CSS сервиса получает палитру из tokens.css",
        multiline=True,
    ),
    UiCanonRule(
        "hex_colors",
        r"#[0-9a-fA-F]{3,8}\b|rgba?\(\s*\d",
        ("apps",),
        "soft",
        "tokens.css — литеральные цвета вне токенов запрещены (искл. data-URI/svg)",
        path_exclude=r"\.svg|logo|gradient-map",
    ),
    UiCanonRule(
        "innerhtml_raw",
        r"\.innerHTML\s*=|insertAdjacentHTML\(",
        ("apps", "lib"),
        "soft",
        "lit html``/unsafeHTML с явной причиной — innerHTML наружу уязвим",
    ),
    UiCanonRule(
        "setinterval_poll",
        r"setInterval\(",
        ("apps",),
        "soft",
        "Push через фабрику/EventBus — поллинг только с явной причиной в коде",
    ),
    UiCanonRule(
        "window_listeners",
        r"(window|document)\.addEventListener\(",
        ("apps",),
        "soft",
        "useDomEvent базы — авто-снятие на disconnect; голые add/removeEventListener-пары и bound-поля под них — отсебятина",
    ),
    UiCanonRule(
        "manual_busy_state",
        r"this\._(busy|loading|saving)\s*=",
        ("apps",),
        "soft",
        "useOp/createForm состояния — ручной _busy дублирует фабрику",
    ),
    UiCanonRule(
        "ts_controller_cast",
        r"this\.use(?:Resource|Op|Form|CursorList|Facets|Slice)\([^)]*\)\s+as\s",
        ("apps", "lib"),
        "hard",
        "тип контроллера выводится из имени фабрики (PlatformFactoryRegistry); поле — ControllerFor<'<svc>/<entity>'>",
        path_include=r"\.ts$",
    ),
    UiCanonRule(
        "ts_explicit_any",
        r"(?::|\bas|<|,|\|)\s*any\b(?![\w$-])|\bany\[\]",
        ("apps", "lib", "tests"),
        "soft",
        "доменный тип или generic фабрики/контроллера; unknown сужается только на typed boundary",
        path_include=r"\.ts$",
        strip_comments=True,
    ),
    UiCanonRule(
        "ts_double_cast",
        r"\bas\s+unknown\s+as\b",
        ("apps", "lib", "tests"),
        "soft",
        "тип чинится в источнике потери (фабрика, контроллер, transport); двойной каст запрещён",
        path_include=r"\.ts$",
        strip_comments=True,
    ),
    UiCanonRule(
        "ts_type_assertion",
        r"^(?!\s*(?:import|export)\b).*\bas\s+(?!const\b)(?:unknown\b|[A-Z{(\[])",
        ("apps", "lib", "tests"),
        "soft",
        "сужение guard-ом или generic контроллера; каст — только event.target DOM-события",
        path_include=r"\.ts$",
        strip_comments=True,
    ),
    UiCanonRule(
        "ts_non_null_assertion",
        r"[\w$)\]]!(?=[.\[)\];,])",
        ("apps", "lib", "tests"),
        "soft",
        "тип без null в контракте или явный throw на отсутствии значения",
        path_include=r"\.ts$",
        strip_comments=True,
    ),
    UiCanonRule(
        "ts_silent_catch",
        r"\bcatch\s*\{",
        ("apps", "lib", "tests"),
        "soft",
        "catch (err) конкретного класса → *_FAILED или throw; catch без привязки выбрасывает ошибку",
        path_include=r"\.ts$",
        strip_comments=True,
    ),
    UiCanonRule(
        "ts_literal_fallback",
        r"(?:\|\||\?\?)\s*(?:''|\"\"|``|\[\]|\{\}|null\b|undefined\b|0\b|false\b|'—')",
        ("apps", "lib", "tests"),
        "soft",
        "дефолт — только initialSlice/extraInitial фабрики; отсутствие обязательного значения — throw",
        path_include=r"\.ts$",
        strip_comments=True,
    ),
    UiCanonRule(
        "ts_console",
        r"\bconsole\.(?:log|info|warn|error|debug)\(",
        ("apps", "lib"),
        "soft",
        "ошибка — throw или *_FAILED фабрики; диагностика — ?platform_devtools=1",
        path_exclude=r"/events/devtools\.ts$",
        path_include=r"\.ts$",
        strip_comments=True,
        strip_strings=True,
    ),
)


class UiSources:
    """One scan per command. Individual checks can read a fresh tree after edits."""

    def __init__(self) -> None:
        self._scopes: dict[str, tuple[Path, ...]] = {}
        self._text: dict[Path, str] = {}

    def files(self, scope: str) -> tuple[Path, ...]:
        if scope not in self._scopes:
            self._scopes[scope] = tuple(
                path for root in UI_SCOPES[scope]
                for path in sorted(source_files((root,), {".js", ".ts", ".mjs"}, exclude=_SKIP_PARTS, root=REPO_ROOT))
            )
        return self._scopes[scope]

    @cached_property
    def styles(self) -> tuple[Path, ...]:
        return tuple(path for ext in ("html", "css") for path in sorted(REPO_ROOT.glob(f"apps/*/ui/**/*.{ext}")))

    @cached_property
    def radii(self) -> dict[str, str]:
        return radius_scale(self.read(REPO_ROOT / TOKEN_FILE))

    @cached_property
    def additional_radius_sources(self) -> tuple[Path, ...]:
        # Public pages also ship CSS in server templates and standalone storefront blocks.
        assets = ("core/frontend/static/lib", "core/frontend/static/assets/css", "core/frontend/pwa")
        styles = source_files(assets, {".css", ".html"}, exclude=_SKIP_PARTS, root=REPO_ROOT)
        templates = source_files(("apps", "core"), {".py"}, exclude=_SKIP_PARTS, root=REPO_ROOT)
        standalone = tuple(REPO_ROOT / path for path in PUBLIC_STYLES if (REPO_ROOT / path).is_file())
        # Flow HTML is embedded in editor snippets and bundled interfaces, separately from email templates.
        embedded = source_files(("apps/flows/bundles", "core/i18n/translations"), {".json"}, exclude=_SKIP_PARTS, root=REPO_ROOT)
        pages = (p for p in embedded if b"--flow-ui-" in p.read_bytes())
        server = (p for p in templates if b"radius" in p.read_bytes().lower())
        return standalone + tuple(sorted(styles)) + tuple(sorted(server)) + tuple(sorted(pages))

    def read(self, path: Path) -> str:
        if path not in self._text:
            self._text[path] = path.read_text(encoding="utf-8")
        return self._text[path]


_EMBED_ENTRYPOINTS = (
    "core/frontend/static/lib/embed-flow-ui/flow-ui-embed-autoload.ts",
    "core/frontend/static/lib/flow-ui/shell/embed-autoload.ts",
    "core/frontend/static/lib/embed-chat/linnex-embed-autoload.ts",
)

_EMBED_IMPORT_RE = re.compile(
    r"""(?:import|export)[^'"]*?from\s*['"]([^'"]+)['"]"""
    + r"""|import\s*['"]([^'"]+)['"]"""
    + r"""|import\(\s*['"]([^'"]+)['"]\s*\)"""
)

_embed_closure_cache: frozenset[str] | None = None


def embed_closure() -> frozenset[str]:
    """Файлы, загружаемые на внешних сайтах без import-map (embed-автолоады)."""
    global _embed_closure_cache
    if _embed_closure_cache is not None:
        return _embed_closure_cache
    from collections import deque

    static_root = (REPO_ROOT / "core/frontend/static").resolve()
    visited: set[Path] = set()
    q: deque[Path] = deque()
    for ep in _EMBED_ENTRYPOINTS:
        p = (REPO_ROOT / ep).resolve()
        if not p.is_file():
            raise FileNotFoundError(f"embed entrypoint not found: {ep}")
        visited.add(p)
        q.append(p)
    while q:
        cur = q.popleft()
        text = cur.read_text(encoding="utf-8")
        text = re.sub(r"//[^\n]*|/\*.*?\*/", "", text, flags=re.S)
        for m in _EMBED_IMPORT_RE.finditer(text):
            spec = next((g for g in m.groups() if g), None)
            if spec is None or not spec.startswith((".", "/")):
                continue
            tgt = (cur.parent / spec).resolve()
            if tgt.suffix == ".js" and not tgt.exists() and tgt.with_suffix(".ts").exists():
                tgt = tgt.with_suffix(".ts")
            if not tgt.exists() or tgt in visited:
                continue
            try:
                _ = tgt.relative_to(static_root)
            except ValueError:
                continue
            visited.add(tgt)
            q.append(tgt)
    _embed_closure_cache = frozenset(
        p.relative_to(REPO_ROOT).as_posix() for p in visited
    )
    return _embed_closure_cache


def _blank_one_string(text: str, start: int) -> tuple[str, int]:
    """Гасит одну строку с позиции открывающей кавычки. Возвращает текст и индекс после неё."""
    quote = text[start]
    out = [quote]
    i = start + 1
    length = len(text)
    while i < length:
        cur = text[i]
        if cur == "\\":
            out.append(" ")
            i += 1
            if i < length:
                out.append("\n" if text[i] == "\n" else " ")
                i += 1
            continue
        if quote == "`" and cur == "$" and i + 1 < length and text[i + 1] == "{":
            out.append("${")
            i += 2
            depth = 1
            while i < length and depth > 0:
                if text[i] in "\"'`":
                    nested, i = _blank_one_string(text, i)
                    out.append(nested)
                    continue
                if text[i] == "{":
                    depth += 1
                elif text[i] == "}":
                    depth -= 1
                out.append(text[i])
                i += 1
            continue
        if cur == quote:
            out.append(cur)
            return "".join(out), i + 1
        out.append("\n" if cur == "\n" else " ")
        i += 1
    return "".join(out), i


LINE_COMMENT = re.compile(r"(^|[ \t])//[^\n]*", re.M)
BLOCK_COMMENT = re.compile(r"^[ \t]*/\*.*?\*/", re.M | re.S)


def blank_comments(text: str) -> str:
    """Гасит комментарии пробелами той же длины: апостроф в комментарии не открывает строку."""
    text = BLOCK_COMMENT.sub(lambda match: re.sub(r"[^\n]", " ", match.group(0)), text)
    return LINE_COMMENT.sub(lambda match: match.group(1) + " " * (len(match.group(0)) - len(match.group(1))), text)


def blank_string_literals(text: str) -> str:
    """Заменяет содержимое строк пробелами, переводы строк оставляет."""
    out: list[str] = []
    i = 0
    length = len(text)
    while i < length:
        if text[i] in "\"'`":
            blanked, i = _blank_one_string(text, i)
            out.append(blanked)
            continue
        out.append(text[i])
        i += 1
    return "".join(out)


def _undefined_tokens(pattern: str, sources: UiSources) -> list[tuple[Path, str, int, str]]:
    """References with no declaration anywhere in the UI, including Lit styleMap and setProperty."""
    roots = [*REPO_ROOT.glob("apps/*/ui"), REPO_ROOT / "core/frontend/static/lib",
             REPO_ROOT / "core/frontend/static/assets/css"]
    declaration = re.compile(r"""(?:setProperty\(\s*['"](--[\w-]+)|(--[\w-]+)['"]?\s*:)""")
    reference = re.compile(pattern)
    declarations: set[str] = set()
    uses: list[tuple[Path, str, int, str]] = []
    for root in sorted(roots):
        for path in sorted(root.rglob("*")):
            if path.suffix not in {".ts", ".js", ".css", ".html"} or _SKIP_PARTS.intersection(path.parts):
                continue
            rel = path.relative_to(REPO_ROOT).as_posix()
            text = sources.read(path)
            text = re.sub(r"/\*.*?\*/", lambda match: "\n" * match[0].count("\n"), text, flags=re.S)
            declarations.update(match[1] or match[2] for match in declaration.finditer(text))
            for match in reference.finditer(text):
                uses.append((path, rel, text.count("\n", 0, match.start()) + 1, match[1]))
    return [use for use in uses if use[3] not in declarations]


def iter_findings(rule: UiCanonRule, sources: UiSources | None = None) -> list[tuple[Path, str, int, str]]:
    """(path, rel, line_no, line) по правилу."""
    sources = sources or UiSources()
    if rule.rule_id == "css_undefined_tokens":
        return _undefined_tokens(rule.pattern, sources)
    path_ex = re.compile(rule.path_exclude) if rule.path_exclude else None
    path_in = re.compile(rule.path_include) if rule.path_include else None
    embed_ex = embed_closure() if rule.exempt_in_embed_closure else frozenset[str]()
    content_re = re.compile(rule.pattern) if rule.kind == "content" else None
    findings: list[tuple[Path, str, int, str]] = []
    owners: dict[str, tuple[str, int]] = {}
    for scope in rule.scopes:
        paths = sources.files(scope)
        if scope == "apps" and rule.rule_id in STRICT_UI_RULE_IDS:
            paths += sources.styles
        if scope == "lib" and rule.rule_id == "css_radii":
            paths += sources.additional_radius_sources
        for path in paths:
            rel = path.relative_to(REPO_ROOT).as_posix()
            if path_ex and path_ex.search(rel):
                continue
            if path_in and not path_in.search(rel):
                continue
            if rel in embed_ex:
                continue
            if rule.kind == "file":
                findings.append((path, rel, 0, rel))
                continue
            assert content_re is not None
            try:
                raw_text = sources.read(path)
            except UnicodeDecodeError:
                continue
            # Файл-pragma: `// ui-canon: allow <rule_id>` — осознанное исключение
            # (легитимный кейс, задокументированный в коде).
            if rule.rule_id not in STRICT_UI_RULE_IDS and re.search(rf"ui-canon:\s*allow\s+{re.escape(rule.rule_id)}\b", raw_text):
                continue
            if rule.rule_id == "css_radii":
                for line, detail in radius_findings(raw_text, rel, content_re, sources.radii):
                    findings.append((path, rel, line, detail))
                continue
            if rule.rule_id in {"css_colors", "css_duplicates"}:
                # Exclude non-style data, SVGs and canvas drawing code.
                blocks = r"<style\b[^>]*>([\s\S]*?)</style>" if path.suffix == ".html" else r"\bcss\s*`([^`]*)`"
                styles = [(0, raw_text)] if path.suffix == ".css" else [
                    (block.start(1), block[1]) for block in re.finditer(blocks, raw_text)
                ]
                for start, style in styles:
                    for match in content_re.finditer(style):
                        if rule.rule_id == "css_colors":
                            line = raw_text.count("\n", 0, start + match.start()) + 1
                            findings.append((path, rel, line, match[0]))
                            continue
                        body = " ".join(match[1].split())
                        if body.count(";") < 5 or not re.search(r"color:|border-radius:|background:|box-shadow:", body):
                            continue
                        line = raw_text.count("\n", 0, start + match.start()) + 1
                        owner, first = owners.setdefault(body, (rel, line))
                        if owner != rel:
                            findings.append((path, rel, line, f"{owner}:{first} — {body[:100]}"))
                continue
            if rule.strip_strings:
                raw_text = blank_string_literals(raw_text)
            if rule.strip_comments:
                raw_text = re.sub(r"//[^\n]*|/\*.*?\*/", "", raw_text, flags=re.S)
            if rule.multiline:
                for m in content_re.finditer(raw_text):
                    line_no = raw_text.count("\n", 0, m.start()) + 1
                    findings.append((path, rel, line_no, m.group(0)[:160].replace("\n", " ")))
                continue
            lines = raw_text.splitlines()
            for i, line in enumerate(lines, 1):
                if content_re.search(line):
                    findings.append((path, rel, i, line.strip()[:160]))
    return findings
