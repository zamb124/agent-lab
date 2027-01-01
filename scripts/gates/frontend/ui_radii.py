"""Проверка формы элементов UI Kit и потребителей общей шкалы скруглений."""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from pathlib import Path

TOKEN_FILE = Path("core/frontend/static/assets/css/tokens.css")
RADIUS_PATTERN = (
    r"(?<![\w-])(?P<name>border-(?:(?:top|bottom|start|end)-(?:left|right|start|end)-)?radius"
    + r"""|--[\w-]*radius[\w-]*|border(?:(?:Top|Bottom)(?:Left|Right)|(?:Start|End){2})?Radius)\s*[:=]\s*['"]?(?P<value>[^;\n}'"`]+)"""
)
_SCALE = re.compile(r"--(?:radius-[\w-]+|control-radius(?:-compact|-dense)?)$")
_TOKEN = re.compile(r"var\((--[\w-]*radius[\w-]*)(?:,\s*(var\(--[\w-]+\)|[^()]+))?\)")
_PILL = re.compile(r"\.(?:[\w-]+-)?(?:badge|chip|tag|icon-btn|btn-icon|icon-button|tool-btn|graph-action|price-action)$")
_ROUND_COMMAND = re.compile(
    r"\.(?:add|close|head|hint|fmt|create|reset|rail|play|tile|mini|swap|section-action|pm-bubble|pm-block-add|pm-block-handle)-btn$"
    + r"|\.(?:image-toggle|thread-expand|clear-query|row-commands|ki-file-remove|neighbor-remove|copy-day|icon-pick|score-filter)$"
)
_OBJECT_CARD = re.compile(
    r"\.(?:(?:flow|model|company|picker|user|warehouse|task|scan|type|ki-type|integration|provider|custom-provider|search-provider)-card|entity-card-item)$"
)
_THUMBNAIL = re.compile(r"\.(?:thumb|thumb-empty|photo-thumb|source-thumb|fthumb|pimg|pimg-ph|opt-photo)$")
_SURFACE = re.compile(r"\.(?:[\w-]+-)?(?:tooltip|card|panel|dialog|modal|popover)$|^\.menu$")


def radius_scale(css: str) -> dict[str, str]:
    """The root stylesheet owns the scale. Aliases never define a second size."""
    return {m["name"]: m["value"].strip() for m in re.finditer(RADIUS_PATTERN, css) if _SCALE.fullmatch(m["name"])}


# Specific surfaces for which the component name disambiguates a generic CSS class.
# Values name tokens, not pixel sizes. The surrounding surface owns embedded edges.
_SURFACES = {
    ("block.styles.ts", ".fu-tabs > nav"): "--radius-full",
    ("block.styles.ts", ".fu-tabs > nav button"): "inherit",
    ("worktracker-list.styles.ts", "::slotted(.wt-list-row)"): "--radius-md",
    ("shop-orders-page.ts", ".card"): "--radius-lg",
    ("shop-builder-page.ts", ".loyprog .lseg button"): "inherit",
    ("shop-builder-page.ts", ".devices button"): "--radius-full",
    ("editor-chrome.styles.ts", ".selection .align button"): "--radius-full",
    ("platform-map.ts", ".pm-route-clear"): "--radius-full",
    ("platform-map.ts", ".pm-route-legs"): "--radius-lg",
    ("platform-map.ts", ".pm-route-modes"): "--radius-full",
    ("platform-map.ts", ".pm-route-modes button"): "inherit",
    ("platform-calendar.ts", ".view-segment"): "--radius-full",
    ("platform-calendar.ts", ".view-segment button"): "inherit",
    ("flow-ui-share-menu.ts", ".options"): "--radius-full",
    ("flow-ui-share-menu.ts", ".options button"): "inherit",
    ("flow-ui-share-menu.ts", "input"): "--control-radius",
    ("marketing-section.styles.ts", ".marketing-industry-links a"): "--radius-lg",
    ("marketing-section.styles.ts", ".marketing-content-card"): "--radius-lg",
    ("marketing-section.styles.ts", ".marketing-feature-card"): "--radius-lg",
    ("product-agents-page.ts", ".agents-feature-card"): "--radius-lg",
    ("tag-input.ts", ".tag::before"): "--radius-full",
    ("entities-page.ts", ".merge-mark"): "--radius-full",
    ("platform-work-item-board.ts", ".count"): "--radius-full",
    ("flow-ui-workspace.styles.ts", ".entry .options"): "--radius-full",
    ("flow-ui-workspace.styles.ts", ".draft button"): "--radius-full",
    ("flow-ui-workspace.styles.ts", ".context > button"): "--radius-full",
    ("flow-ui-workspace.styles.ts", ".current-project"): "--radius-full",
    ("stock-tsd-run.ts", ".commit-btn"): "--radius-2xl",
    ("stock-tsd-run.ts", ".commit-thumb"): "--radius-lg",
    ("tsd-entity-sheet.ts", ".photo"): "--radius-sm",
    ("tsd-entity-sheet.ts", ".photo-placeholder"): "--radius-sm",
    ("tsd-exception-sheet.ts", ".photo-add"): "--radius-sm",
    ("account.py", ".diph"): "--radius-sm",
    ("product.py", ".cl img.climg"): "--radius-sm",
    ("catalog.py", ".item .pimg img"): "inherit",
    ("public-search.styles.ts", ".examples button"): "--radius-full",
    ("companion-shell.ts", ".cta"): "--radius-full",
    ("wiki-public-preview-page.ts", ".nav-btn"): "--radius-full",
    ("shop-category-tree.ts", ".toggle"): "--radius-full",
    ("checkout.py", ".amapbtn"): "--radius-full",
    ("shop-brand-editor.ts", ".fab"): "--radius-full",
    ("shop-hours-editor.ts", ".preset"): "--radius-full",
    ("sync-message-composer.ts", ".emoji-popup button"): "--radius-full",
    ("entity-type-preset-picker-modal.ts", ".kind-btn"): "--radius-full",
    ("access-grant-row.ts", ".revoke-btn"): "--control-radius-dense",
    ("office-access-modal.ts", ".member-row .remove-btn"): "--control-radius-dense",
    ("platform-service-switcher-sheet.ts", ".logout-btn"): "--control-radius",
    ("flow-ui-workspace-repository.ts", ".repository button"): "--radius-full",
    ("block.styles.ts", ".fu-prompts button"): "--radius-full",
    ("entity-detail-page.ts", ".detail-template-pencil"): "--radius-full",
    ("office-file-details-panel.ts", ".actions .favorite"): "--radius-full",
    ("office-explorer-tree.ts", ".treeitem"): "--radius-md",
    ("office-explorer-tree.ts", ".toggle"): "--radius-full",
    ("platform-calendar.ts", ".event-compose-select"): "--control-radius",
    ("platform-calendar.ts", ".event-compose-title-input"): "--control-radius",
    ("platform-calendar.ts", ".event-compose-input"): "--control-radius",
    ("platform-calendar.ts", ".event-compose-pill"): "--radius-full",
    ("platform-emoji-picker.ts", ".cell"): "--radius-full",
    ("platform-trace-viewer.ts", ".toggle"): "--radius-full",
    ("platform-date-picker.ts", ".dp-portal-popup .text-btn"): "--control-radius-dense",
    ("prosemirror.css", ".pm-editor .pm-code-block-lang"): "--radius-full",
    ("provider-selector.ts", ".card"): "--radius-md",
    ("platform-map.ts", ".pm-ctrl"): "--radius-lg",
    ("platform-map.ts", ".pm-status"): "--radius-full",
    ("platform-map.ts", ".pm-search-input"): "--radius-full",
    ("flow-ui-model-picker.ts", ".trigger"): "--radius-full",
    ("flow-ui-model-picker.ts", ".search"): "--radius-full",
    ("flow-ui-model-picker.ts", ".reveal"): "--radius-full",
    ("flow-ui-model-picker.ts", ".filters button"): "--radius-full",
    ("platform-log-viewer.ts", ".log-copy-btn"): "--radius-full",
    ("model-ranking.styles.ts", ".score-filter button"): "--radius-full",
    ("glass-button.ts", "button"): "--control-radius",
    ("platform-calendar.ts", ".integration-tabs button"): "--radius-full",
    ("platform-mail-modal.ts", ".list-search"): "--control-radius-compact",
    ("platform-picker-card.ts", ":host([row])"): "--radius-lg",
    ("namespaces-page.ts", ".card"): "--radius-lg",
    ("product-card.ts", ".code"): "--radius-full",
    ("platform-mail-modal.ts", ".msg-rag-status"): "--radius-full",
    ("platform-file-card.ts", ".card"): "--radius-lg",
    ("entity-card.ts", ":host"): "--radius-lg",
    ("inference-models-page.ts", ".add-card"): "--radius-lg",
    ("company-voice-providers-page.ts", ".card"): "--radius-lg",
    ("company-voice-providers-page.ts", ".pron-card"): "--radius-lg",
    ("stock-tsd-home-page.ts", ".wave-item"): "--radius-lg",
    ("glass-card.ts", ":host"): "--radius-lg",
    ("glass-toast.ts", ".toast"): "--radius-xl",
    ("platform-popover.ts", ".surface"): "--radius-lg",
    ("platform-button.ts", ":host([toolbar]) button.btn"): "inherit",
    ("platform-button.ts", ':host([density="compact"])'): "--control-radius-compact",
    ("platform-button.ts", ':host([density="dense"])'): "--control-radius-dense",
    ("platform-button.ts", ":host([icon-only])"): "--radius-full",
    ("platform-button.ts", ":host([icon-only]) button"): "inherit",
    ("flow-ui-conversation.styles.ts", ".composer-file-chip button"): "--radius-full",
    ("platform-switch.ts", ".track"): "--radius-full",
    ("platform-switch.ts", ".track::after"): "50%",
    ("flows-canvas-context-menu.ts", ":host"): "--radius-lg",
    ("sync-chat-header.ts", ".menu-flyout"): "--radius-lg",
    ("sync-call-overlay-modal.ts", ".menu-row-btn"): "--radius-sm",
    ("sync-message-context-menu.ts", ".reactions button"): "--radius-full",
    ("sync-message-bubble.ts", ".reaction-pending-emoji"): "--radius-full",
    ("geo-route-lab-page.ts", ".map-tools"): "--radius-xl",
    ("geo-route-lab-page.ts", ".map-modes"): "--radius-xl",
    ("platform-menu.ts", ".item"): "--radius-sm",
    ("platform-menu.ts", ':host([radio]) .item'): "--radius-md",
    ("platform-segmented-control.ts", ".root"): "--radius-full",
    ("platform-segmented-control.ts", ".segment"): "inherit",
    ("platform-segmented-control.ts", ':host([orientation="vertical"]) .root'): "--radius-lg",
    ("platform-segmented-control.ts", ':host([orientation="vertical"]) .segment-wrap'): "--radius-md",
    ("platform-work-item-badge.ts", ".badge"): "--radius-md",
    ("platform-calendar.ts", ".event-chip"): "--radius-sm",
    ("platform-calendar.ts", ".day-event-block.event-chip"): "--radius-md",
    ("platform-price-chip.ts", "button"): "--radius-full",
    ("platform-price-chip.ts", ":host([detailed]) button"): "--radius-md",
    ("platform-bottom-nav.ts", ".nav-capsule"): "--platform-bottom-nav-radius",
    ("platform-services-launcher.ts", ".icon-wrap"): "--radius-brand",
    ("sync-chat-avatar.ts", ".avatar[data-employee]"): "--radius-brand",
    ("sync-call-overlay-modal.ts", ".employee-body .avatar"): "--radius-brand",
    ("sync-message-bubble.ts", ".bubble"): "--sync-bubble-radius",
    ("sync-message-composer.ts", ".pill"): "--radius-2xl",
    ("field-pill.styles.ts", ".field-pill-enum-chevron"): "--radius-full",
    ("sync-channel-row.ts", ".gear"): "--radius-full",
    ("sync-thread-drawer.ts", ".close"): "--radius-full",
    ("sync-message-file.ts", "a"): "--radius-full",
    ("provider-settings-link.ts", "a.compact"): "--radius-full",
    ("documents-explorer.styles.ts", ".mobile-catalog-btn"): "--radius-full",
    ("field-pill.styles.ts", ".field-pill"): "--field-pill-radius",
    ("field-pill.styles.ts", ".field-pill--compact"): "--field-pill-compact-radius",
    ("field-pill.styles.ts", ".field-pill.field-pill--compact.field-pill--dense"): "--field-pill-dense-radius",
    ("button.styles.ts", ".btn"): "--btn-radius",
    ("button.styles.ts", ".btn.sm"): "--control-radius-compact",
}


# These pages and widgets can be rendered outside the platform shell.
PUBLIC_STYLES = (
    Path("docs/assets/stylesheets/documentation-header.css"),
    Path("mobile/scripts/aso.html"),
    Path("scripts/stress/lib/report.ts"),
    Path("scripts/seo/blog_shell.html"),
    Path("scripts/tools/rkn_notice.html"),
)
_STANDALONE = {
    *PUBLIC_STYLES,
    Path("apps/flows/src/api/v1/browser_preview.py"),
    Path("apps/frontend/api/mcp_oauth.py"),
    Path("apps/office/services/viewer_frame.py"),
    Path("apps/shop/ui/pages/shop-settings-page.ts"),
    Path("core/api/integration_oauth_error_html.py"),
    Path("core/frontend/static/lib/components/platform-customer-auth.ts"),
    Path("core/middleware/auth/company_access_error_page.py"),
}
_ROOT_ROLES = {
    "--documents-stage-host-radius": "--radius-lg",
    "--marketing-shot-radius": "--radius-xl",
    "--wiki-cover-radius": "--radius-lg",
    "--worktracker-surface-radius": "--radius-lg",
    "--btn-radius": "--control-radius",
    "--field-pill-radius": "--control-radius",
    "--field-pill-compact-radius": "--control-radius-compact",
    "--field-pill-dense-radius": "--control-radius-dense",
    "--platform-bottom-sheet-radius": "--radius-3xl",
    "--platform-bottom-nav-radius": "--radius-2xl",
    "--sync-bubble-radius": "--radius-2xl",
    "--sync-bubble-radius-grouped": "--radius-inset",
    "--sync-video-radius": "--radius-lg",
}
_ROLE_PROPERTIES = {
    "border-radius", "--field-pill-radius", "--field-pill-compact-radius", "--field-pill-dense-radius", "--btn-radius",
}
_DEFAULTS = {
    "--platform-map-radius": "--radius-lg",
}


_LOCAL_RADII = {
    "--radius", "--flow-ui-radius", "--modal-content-radius", "--docs-radius",
    "--pca-sheet-radius", "--pca-card-radius", "--pca-item-radius", "--pca-control-radius",
}


_ICON_DIMENSION = re.compile(
    r"(?:^|;)\s*(width|height|inline-size|block-size)\s*:\s*"
    r"(\d+(?:\.\d+)?px|var\(--[\w-]+\))\s*(?:!important\s*)?(?=;|$)"
)
_DECLARATION_BLOCK = re.compile(r"\{([^{}]*)\}")


_COMMAND_GROUP = re.compile(
    r"\.(?:[\w-]+-)?(?:actions|commands|controls|toolbar|buttons|fbtns|tool-group|search-scope|quick-reactions)"
    r"(?:--compact)?(?:\:has\([^{}]*\))?$"
)
_TIGHT_GAP = re.compile(r"(?:^|;)\s*(?:column-|row-)?gap\s*:\s*(?:0|[0-3]px)\s*(?:!important\s*)?(?=;|$)")


def _command_geometry_findings(blocks: str, component: str) -> Iterator[tuple[int, str]]:
    """Inspect adjacent commands and both axes of individual buttons."""
    for match in _DECLARATION_BLOCK.finditer(blocks):
        body = match[1]
        if "gap" in body and _TIGHT_GAP.search(body):
            start = max(blocks.rfind(c, 0, match.start()) for c in "};`{")
            for selector in blocks[start + 1:match.start()].split(","):
                if _COMMAND_GROUP.search(selector.strip()):
                    yield blocks.count("\n", 0, match.start()) + 1, f"{selector.strip()} требует зазор не меньше --toolbar-action-gap"
                    break
        if "width" not in body and "inline-size" not in body:
            continue
        if "height" not in body and "block-size" not in body:
            continue
        sizes = dict(_ICON_DIMENSION.findall(body))
        for width, height in (("width", "height"), ("inline-size", "block-size")):
            if width not in sizes or height not in sizes:
                continue
            x, y = sizes[width], sizes[height]
            if x == y and not x.endswith("px"):
                continue
            round_action = (
                x == y and "var(--radius-full)" in body
                and re.search(r"\bcursor\s*:\s*pointer\b", body)
            )
            boundary = max(blocks.rfind(c, 0, match.start()) for c in "};`{")
            for selector in blocks[boundary + 1:match.start()].split(","):
                role = selector.strip()
                if round_action or _ROUND_COMMAND.search(role) or role.endswith((
                    ".icon-btn", ".btn-icon", ".icon-button", ".icon-only", ".devices button", ".selection .align button",
                )) or (component == "office-explorer-tree.ts" and role == ".toggle"):
                    reason = (
                        "задайте размер команды токеном платформы"
                        if x == y else f"требует одинаковые {width} и {height} ({x}, {y})"
                    )
                    yield blocks.count("\n", 0, match.start()) + 1, f"{role} {reason}"
                    break


def _role_error(component: str, selector: str, value: str) -> str:
    # Only the subject of the selector carries the role. A child of a chip can be a card.
    role = selector.strip().replace("'", '"')
    if re.search(r"\[(?:data-)?selected(?:=[^]]+)?\]\)?$", role):
        return "задайте форму в основном стиле элемента, вне состояния выбора"
    if "::" not in role and (
        re.search(r":(?:hover|focus(?:-visible|-within)?|active|disabled|enabled)\b", role)
        or re.search(r"\[aria-(?:expanded|pressed|selected|disabled|checked|busy)\b[^]]*\]$", role)
    ):
        return "задайте форму в основном стиле элемента, вне состояния взаимодействия"
    expected = _SURFACES.get((component, role))
    if not expected and (
        _PILL.search(role) or _ROUND_COMMAND.search(role)
        or role in {".pill", ".segment-wrap", ":host([toolbar])", ".btn.icon-only"}
    ):
        expected = "--radius-full"
    if not expected and _THUMBNAIL.search(role):
        expected = "--radius-sm"
    if not expected and role == ".link-url":
        expected = "--radius-md"
    if not expected and role == ".toast":
        expected = "--radius-xl"
    if not expected and (role == ".menu" or _OBJECT_CARD.search(role)):
        expected = "--radius-lg"
    if not expected and role.endswith((".tooltip", "-tooltip")):
        expected = "--radius-md"
    if expected:
        token = _TOKEN.fullmatch(value)
        actual = token[1].replace("--flow-ui-radius-", "--radius-") if token else value
        if actual != expected:
            return f"{role} требует {expected}"
    elif _SURFACE.search(role):
        for part in _TOKEN.finditer(value):
            key = part[1].replace("--flow-ui-", "--")
            if key.startswith("--control-radius") or (
                key.startswith("--radius-") and key not in {"--radius-md", "--radius-lg", "--radius-xl", "--radius-2xl"}
            ):
                return f"{role} требует радиус поверхности"
        if value == "50%":
            return f"{role} требует радиус поверхности"
    return ""


def _value_error(value: str, scale: Mapping[str, str], path: Path) -> str:
    if value in ("inherit", "0", "50%"):
        return ""
    residue = _TOKEN.sub("0", value)
    if not re.fullmatch(r"0(?:\s+0){0,3}", residue):
        return "нужен токен радиуса"
    for token in _TOKEN.finditer(value):
        key, fallback = token.groups()
        canonical = key.replace("--flow-ui-", "--")
        if canonical not in scale and key not in _ROOT_ROLES and key not in _DEFAULTS and key not in _LOCAL_RADII:
            return f"в tokens.css отсутствует {key}"
        if fallback and fallback.startswith("var("):
            expected = _DEFAULTS.get(key, key.replace("--flow-ui-", "--"))
            if fallback != f"var({expected})" or expected not in scale:
                return f"проверьте запасной токен {fallback} для {key}"
        elif fallback and path not in _STANDALONE:
            return "числовой резерв допустим только в автономном HTML"
        elif fallback and scale.get(key) != fallback:
            return f"запасное значение должно совпасть с {key} в tokens.css"
    return ""


def radius_findings(
    source: str, rel: str, pattern: re.Pattern[str], scale: Mapping[str, str],
) -> Iterator[tuple[int, str]]:
    """Inspect declarations, including inline styles and styles in server-rendered HTML."""
    if not any(key in source for key in ("radius", "Radius", "width", "inline-size", "gap")):
        return
    css = re.sub(r"/\*.*?\*/", lambda m: "\n" * m[0].count("\n"), source, flags=re.S)
    path = Path(rel)
    # A Lit mixin such as ${graphFrame} isn't a CSS block. Preserve offsets
    # so the selector, value and line number still refer to the same rule.
    blocks = re.sub(r"\$\{[^{}`]*\}", lambda m: " " * len(m[0]), css) if path.suffix in {".ts", ".js", ".mjs"} else css
    yield from _command_geometry_findings(blocks, path.name)
    for match in pattern.finditer(css):
        name = match["name"]
        value = match["value"].strip().removesuffix("!important").strip()
        if path == TOKEN_FILE and name in _ROOT_ROLES:
            expected = _ROOT_ROLES[name]
            error = "" if value == f"var({expected})" else f"требует {expected}"
        elif name.startswith(("--flow-ui-radius-", "--flow-ui-control-radius")):
            expected = name.replace("--flow-ui-", "--")
            error = "" if expected in scale and value == f"var({expected})" else f"требует {expected}"
        elif _SCALE.fullmatch(name):
            if path == TOKEN_FILE:
                continue
            error = f"{name} задаётся только в tokens.css"
        else:
            error = _value_error(value, scale, path)
            if not error and name in _ROLE_PROPERTIES:
                start = blocks.rfind("{", 0, match.start())
                # Standalone Lit style fragments have no selector. Never reuse
                # the last selector from a preceding template literal.
                if start > css.rfind("`", 0, match.start()):
                    boundary = max(blocks.rfind(c, 0, start) for c in "};`{")
                    for selector in blocks[boundary + 1:start].split(","):
                        error = _role_error(path.name, selector, value)
                        if error:
                            break
        if error:
            yield css.count("\n", 0, match.start()) + 1, f"{name}: {value} — {error}"
