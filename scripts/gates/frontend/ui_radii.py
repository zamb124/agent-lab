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
    r"\.(?:(?:flow|model|company|picker|subject|user|warehouse|task|scan|type|ki-type|ki-mode|mobile-product|member|tpl|lot|event|suggest|integration|provider|custom-provider|search-provider)-card|entity-card-item)$"
)
_METRIC_CARD = re.compile(r"\.(?:metric|metric-card|kpi|pulse-stat|ki-summary-card|summary-item)$")
_DROP_ZONE = re.compile(r"\.(?:[\w-]+-)?(?:dropzone|drop-zone|file-drop-target|dropzone-panel)$")
_FILTER_TAG = re.compile(r"\.(?:filter-tag|filter-chip|kind-btn)(?:[.:\[][^\s>+~]*)?$")
_SQUARE_THUMBNAIL = re.compile(
    r"\.(?:thumb|thumb-empty|photo-thumb|photo-add|photo-placeholder|pimg|pimg-ph|expected-img|line-img)$"
)
_THUMBNAIL = re.compile(r"\.(?:source-thumb|fthumb|opt-photo|photo-picker|photo-box)$")
_ACTION_MENU = re.compile(r"\.(?:[\w-]+-)?(?:menu|menu-flyout|dropdown)$")
_MENU_ROWS = {
    "sync-guide-picker.ts": ("button", ".results"),
    "platform-command-palette.ts": (".item", ".results"),
    "platform-service-switcher-sheet.ts": (".company-picker-item", ".company-picker-list"),
    "office-catalog-picker-sheet.ts": (".item", ".list"),
    "access-page.ts": (".picker-item", ".picker-list"),
}
_ACTION_ITEM = re.compile(r"\.(?:[\w-]+-)?(?:menu-item|menu-row-btn|dropdown-item)$")
_SHARED_MESSAGE = re.compile(
    r"\.(?:inherited-banner|flows-vars-hint|variables-hint|missing-banner|analysis-notice(?:\.compact)?|"
    r"summary-attachment-notice|apply-error-banner|note-preview-error|mail-html-banner|info-box|info-banner|"
    r"mcp-(?:picker-)?test-feedback(?:[.\[][^\s>+~]*)?)$"
)
_INLINE_MESSAGE = re.compile(
    r"\.(?:properties-error|restore-error|delete-error|move-error|(?:task-)?release-error|fu-block-error)$"
)
_SURFACE = re.compile(r"\.(?:[\w-]+-)?(?:tooltip|card|panel|dialog|modal|popover)$")


def radius_scale(css: str) -> dict[str, str]:
    """The root stylesheet owns the scale. Aliases never define a second size."""
    return {m["name"]: m["value"].strip() for m in re.finditer(RADIUS_PATTERN, css) if _SCALE.fullmatch(m["name"])}


_SEGMENT_GROUPS = {
    "platform-segmented-control.ts": ".root",
    "platform-calendar.ts": ".view-segment",
    "platform-markdown-editor.ts": ".mode-switch",
    "flow-ui-share-menu.ts": ".options",
    "flows-interface-properties-panel.ts": ".align-picker",
    "model-ranking.styles.ts": ".score-filter",
    "block.styles.ts": ".fu-tabs > nav",
}

# Specific surfaces for which the component name disambiguates a generic CSS class.
# Values name tokens, not pixel sizes. The surrounding surface owns embedded edges.
_SURFACES = {
    ("filter-tag.ts", ".category-list > .filter-tag"): "--radius-md",
    ("landing-header.ts", ".mobile-menu-panel"): "--radius-2xl",
    ("block.styles.ts", ".fu-metric"): "--radius-md",
    ("file-drop-zone.ts", ".drop-zone"): "inherit",
    ("sync-message-composer.ts", ".att"): "--radius-full",
    ("sync-message-composer.ts", ".voice-draft-remove"): "--radius-full",
    ("knowledge-import-modal.ts", ".ki-file-remove"): "--radius-full",
    ("sync-message-composer.ts", ".mention-popup"): "--radius-lg",
    ("sync-message-composer.ts", ".mention-popup .item"): "--radius-sm",
    ("platform-map.ts", ".pm-suggest"): "--radius-lg",
    ("platform-map.ts", ".pm-suggest-item"): "--radius-sm",
    ("platform-calendar.ts", ".attendees-dropdown"): "--radius-lg",
    ("platform-calendar.ts", ".attendee-option"): "--radius-sm",
    ("tracing-page.ts", ".suggest"): "--radius-lg",
    ("tracing-page.ts", ".suggest-item"): "--radius-sm",
    ("networkle-shared.styles.ts", ".typeahead .results"): "--radius-lg",
    ("networkle-shared.styles.ts", ".typeahead .result-row"): "--radius-sm",
    ("sync-message-composer.ts", ".emoji-popup"): "--radius-lg",
    ("billing-admin-page.ts", ".source"): "--radius-full",
    ("flows-base-resource-editor.ts", ".id"): "--radius-full",
    ("auth-modal.ts", ".error"): "--radius-md",
    ("company-modal.ts", ".error"): "--radius-md",
    ("stock-tsd-login-page.ts", ".error"): "--radius-md",
    ("html.ts", ".error"): "--radius-md",
    ("block.styles.ts", ".fu-tabs > nav button"): "inherit",
    ("worktracker-list.styles.ts", "::slotted(.wt-list-row)"): "--radius-md",
    ("shop-builder-page.ts", ".loyprog .lseg button"): "inherit",
    ("shop-builder-page.ts", ".devices button"): "--radius-full",
    ("editor-chrome.styles.ts", ".selection .align button"): "--radius-full",
    ("platform-map.ts", ".pm-route-clear"): "--radius-full",
    ("platform-map.ts", ".pm-route-legs"): "--radius-lg",
    ("platform-map.ts", ".pm-route-modes"): "--radius-full",
    ("platform-map.ts", ".pm-route-modes button"): "inherit",
    ("model-ranking.styles.ts", ".score-filter button"): "inherit",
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
    ("account.py", ".diph"): "--radius-sm",
    ("product.py", ".cl img.climg"): "--radius-sm",
    ("catalog.py", ".item .pimg img"): "inherit",
    ("public-search.styles.ts", ".examples button"): "--radius-full",
    ("companion-shell.ts", ".cta"): "--radius-full",
    ("wiki-public-preview-page.ts", ".nav-btn"): "--radius-full",
    ("shop-category-tree.ts", ".toggle"): "--radius-full",
    ("base.py", ".store-action"): "--radius-full",
    ("checkout.py", ".amapbtn"): "--radius-full",
    ("shop-brand-editor.ts", ".fab"): "--radius-full",
    ("shop-hours-editor.ts", ".preset"): "--radius-full",
    ("sync-message-composer.ts", ".emoji-popup button"): "--radius-full",
    ("access-grant-row.ts", ".revoke-btn"): "--control-radius-dense",
    ("office-access-modal.ts", ".member-row .remove-btn"): "--control-radius-dense",
    ("platform-service-switcher-sheet.ts", ".logout-btn"): "--control-radius",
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
    ("glass-button.ts", "button"): "--control-radius",
    ("platform-calendar.ts", ".integration-tabs button"): "--radius-full",
    ("platform-mail-modal.ts", ".list-search"): "--control-radius-compact",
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
    ("flows-canvas-context-menu.ts", ":host"): "--radius-lg",
    ("sync-message-context-menu.ts", ".reactions button"): "--radius-full",
    ("sync-message-bubble.ts", ".reaction-pending-emoji"): "--radius-full",
    ("geo-route-lab-page.ts", ".map-tools"): "--radius-xl",
    ("geo-route-lab-page.ts", ".map-modes"): "--radius-xl",
    ("platform-menu.ts", ".item"): "--radius-sm",
    ("platform-menu.ts", ':host([radio]) .item'): "--radius-md",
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
    Path("core/frontend/static/assets/css/standalone-controls.css"),
    Path("apps/shop/ui/pages/shop-settings-page.ts"),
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


_ACTION_STATE = re.compile(
    r"(?:^|[ >+~])(?:button|\.(?:btn|icon-btn|btn-icon|icon-tool|send-button|[\w-]+-btn))"
    r"[\w.-]*(?::(?:hover|active|focus(?:-visible|-within)?|disabled|enabled)\b"
    r"|\[aria-(?:pressed|selected|disabled|busy)=)[^\s>+~]*$"
)
_ICON_LAYOUTS = {
    "var(--regular-action-size)": "regularIconAction",
    "var(--control-height)": "regularIconAction",
    "var(--inline-action-size)": "inlineIconAction",
    "var(--inline-action-target)": "inlineIconAction",
    "var(--dense-action-size)": "compactIconAction",
    "var(--toolbar-action-height)": "toolbarIconAction",
}
_ICON_DIMENSION = re.compile(
    r"(?:^|;)\s*(width|height|inline-size|block-size)\s*:\s*"
    r"(\d+(?:\.\d+)?px|var\(--[\w-]+\))\s*(?:!important\s*)?(?=;|$)"
)
_DECLARATION_BLOCK = re.compile(r"\{([^{}]*)\}")


_FORM_RADIUS = re.compile(r"(?:^|;)\s*border-radius\s*:\s*var\(--control-radius-(compact|dense)\)\s*(?=;|$)")
_FORM_HEIGHT = re.compile(
    r"(?:^|;)\s*(?:min-)?(?:height|block-size)\s*:\s*"
    r"(\d+(?:\.\d+)?px|var\(--control-height(?:-compact|-dense)?\))\s*(?=;|$)"
)
# Only these roles use a circular frame. Brand marks and editable channel covers differ.
_ROUND_FRAMES = {
    "user-avatar.ts": {".user-avatar"},
    "platform-user-chip.ts": {".avatar"},
    "platform-user-info-modal.ts": {".avatar-lg"},
    "platform-mail-calendar-rail.ts": {".rail-avatar"},
    "platform-mail-modal.ts": {".msg-avatar"},
    "flows-evaluation-transcript.ts": {".avatar", ".event-marker"},
    "block.styles.ts": {".fu-avatar img", ".fu-avatar .initials"},
}
_LABEL_BADGE = re.compile(
    r"\.(?:grant-role|role-tag|scope-tag|relation-chip|lot-badge|wave-state|decision-status|date-soon|date-expired|"
    r"atag|ptag|kind-pill|status-pill|demo-badge|studio-badge|stage-chip)$"
)
_LABEL_ROLES = {
    "scope-stamp.ts": "[data-scope-stamp]",
    "platform-user-info-modal.ts": ".role-chip",
    "platform-work-item-preview.ts": ".pill",
    "platform-work-item-badge.ts": ".pill",
    "work-item-state.styles.ts": ".pill",
    "flows-api-console-modal.ts": ".pill",
    "flows-evaluation-page.ts": ".pill",
    "crawl-report-table.ts": ".status",
    "crawl-report-enrichment-tags.ts": ".tag",
    "namespace-tasks-page.ts": ".status",
}
_COMPACT_BADGE = re.compile(
    r"\.(?:nav-badge|bulk-badge|tab-count|day-count|work-count|examples-category-count|"
    r"entity-type-badge|event-badge|outbox-count|node-run-result-change-badge|"
    r"count-badge|status-badge|kind-badge|rule-lang|event-phase|protocol-badge|flows-vars-badge|examples-popular-badge)$"
)
_REMOVABLE_CHIP = re.compile(r"\.(?:file-chip|att-chip|event-compose-attachment|attendee-tag|bchip)$")
_CHIP_REMOVE = re.compile(r"\.(?:(?:file|att-chip|event-compose-attachment|attendee-tag)-remove|bchip \.x)$")
_KEY_HINT = re.compile(r"(?:^|[\s>+~])kbd(?:\[[^]]+\])?$")
_STATUS_MARKER = re.compile(
    r"\.(?:(?:status|ws|reload|pulse|stream|msg-unread|feed|entity|branch-chip__active)-dot|"
    r"bundle-update-indicator|refresh-indicator|priority-mark|model-pulse|provider-state|"
    r"(?:rank-state|receipt-state|fu-status|doc-status|unread)::before|(?:hero-status|badge)\s+\.dot)$"
)
# Only the element carrying the backing, never the glyph or image inside it.
_ICON_TILE = re.compile(
    r"\.(?:icon-tile|type-mark|mention-row-lead|html-open-mark|provider-logo|"
    r"company-card-icon-wrap|trigger-type-icon-wrap|node-icon-wrap|"
    r"(?:card|company-card|lib-card|warehouse-card|mcp-card|picker|queue|card-type|table-type|type|"
    r"task|catalog|modal|panel|node|option|semantic-index|related|suggest|exc|mcp-branding-preview|"
    r"mcp-branding-row|mcp-picker-server|mcp-picker-tool|tag-group)-icon)(?:[.:\[][^\s>+~]*)?$"
)
_COMPONENT_TILES = {
    "dashboard-quick-action-card.ts": (".icon",),
    "dashboard-stat-tile.ts": (".icon",),
    "platform-empty-state.ts": (".icon",),
    "flows-tool-list.ts": (".symbol",),
    "work-item-notes.ts": (".relation-icon",),
    "public-search.styles.ts": (".site-icon", ".answer-mark"),
}
_METER_PART = re.compile(
    r"\.(?:[\w-]+-)?(?:progress|usage|strength|confidence|duration|meter|bar)-(?:track|fill)"
    r"(?:[.:\[][^\s>+~]*)?(?:\s*>\s*span)?$"
)
_SKELETON = re.compile(
    r"\.(?:motion-skeleton|skeleton-(?:row|line|page)|provider-skeleton-bar)(?![\w-])[^\s>+~]*$"
)
_SKELETON_GROUP = re.compile(r"\.skeleton-(?:rows|conversation)$")
_BLOCK_SIZE = re.compile(r"(?:^|;)\s*(?:min-|max-)?(?:height|block-size)\s*:")
_CHIP_SIZE = re.compile(r"(?:^|;)\s*(?:min-)?(?:width|height|inline-size|block-size)\s*:")
_BADGE_HEIGHT = re.compile(
    r"(?:^|;)\s*(?:min-)?(?:height|block-size)\s*:\s*\d+(?:\.\d+)?(?:px|rem|em)\s*(?:!important\s*)?(?=;|$)"
)
_COMMAND_GROUP = re.compile(
    r"\.(?:[\w-]+-)?(?:actions|ops|tools|commands|controls|toolbar|buttons|fbtns|movebar|tool-group|search-scope|quick-reactions)"
    r"(?:--compact)?(?:\:has\([^{}]*\))?$"
)
_GAP_VALUE = r"(?:var\(--[\w-]+\)|[\d.]+(?:px|rem|em|%)?)"
_SMALL_GAP = r"(?:0(?:\.0+)?|[0-3](?:\.\d+)?px|0?\.(?:[01]\d*|2[0-4]\d*|2)rem)"
_TIGHT_GAP = re.compile(
    rf"(?:^|;)\s*(?:column-|row-)?gap\s*:\s*"
    rf"(?:{_SMALL_GAP}(?:\s+{_GAP_VALUE})?|{_GAP_VALUE}\s+{_SMALL_GAP})\s*(?:!important\s*)?(?=;|$)"
)


def _command_geometry_findings(blocks: str, path: Path) -> Iterator[tuple[int, str]]:
    """Inspect shared control geometry and spacing between adjacent commands."""
    component = path.name
    round_frames = _ROUND_FRAMES.get(component, ())
    menu_rows = _MENU_ROWS.get(component)
    segment_group = _SEGMENT_GROUPS.get(component)
    storefront = path.parent.as_posix().endswith("apps/shop/api/storefront/blocks")
    base_styles = path.as_posix().endswith("platform-element/styles.ts")
    for match in _DECLARATION_BLOCK.finditer(blocks):
        body = match[1]
        tight = "gap" in body and _TIGHT_GAP.search(body)
        fixed = ("height" in body or "block-size" in body) and _BADGE_HEIGHT.search(body)
        chip_size = _CHIP_SIZE.search(body)
        block_size = _BLOCK_SIZE.search(body)
        track_size = component != "progress.ts" and (block_size or "border-radius" in body)
        local_geometry = chip_size or "border-radius" in body
        corner_radius = "radius" in body and re.search(r"\bborder-(?:[\w-]+-)?radius\s*:", body)
        group_gap = "gap" in body and re.search(r"\b(?:row-)?gap\s*:", body)
        if tight or fixed or local_geometry or track_size or corner_radius or group_gap:
            start = max(blocks.rfind(c, 0, match.start()) for c in "};`{")
            for selector in blocks[start + 1:match.start()].split(","):
                role = selector.strip()
                if chip_size and "::" not in role and _ACTION_STATE.search(role):
                    reason = "задайте размеры команды в основном стиле, вне состояния взаимодействия"
                elif (block_size or corner_radius) and component == "flows-editor-header.ts" and role in {".employee-chip", ".problems-btn"}:
                    reason = "используйте pageHeaderActionFrame из button.styles.ts"
                elif local_geometry and (
                    (component == "platform-switch.ts" and ".track" in role)
                    or (component == "block.styles.ts" and ".fu-switch-track" in role)
                ):
                    reason = "размер и форму тумблера задаёт switchTrack из control.styles.ts"
                elif (
                    segment_group
                    and (role == segment_group or role.endswith(" " + segment_group))
                    and (group_gap or (corner_radius and role.replace("'", '"') != ':host([orientation="vertical"]) .root'))
                ):
                    reason = "форму и промежуток переключателя задаёт segmentGroup из control.styles.ts"
                elif local_geometry and component == "flow-ui-workspace-repository.ts" and role == ".repository button":
                    reason = "форму и размер кнопки задаёт toolbarIconAction из button.styles.ts"
                elif storefront and (chip_size or corner_radius) and re.search(
                    r"\.(?:fav|pshare|amloc|pbtn|pbtn-float)(?:\s+svg)?$", role
                ):
                    reason = "размер кнопок витрины и их иконок задаёт .store-action из blocks/base.py"
                elif component != "records.styles.ts" and (
                    corner_radius or group_gap or (block_size and "-row" in role)
                ) and re.search(
                    r"\.(?:members-list|candidate-list|member-row|candidate-row)(?:[.:\[][^\s>+~]*)?$", role
                ):
                    reason = "используйте memberDirectoryStyles или memberPanelStyles из records.styles.ts"
                elif corner_radius and (
                    re.search(r"\.(?:table-wrap|records-table-scroll)$", role)
                    or role.endswith(".records-table tr")
                    or role in {".type-card", ".picker-card", ".catalog-card"}
                    or (role == ":host([row])" and component == "platform-picker-card.ts")
                    or (role in {".card", ".import-card"} and component.startswith("shop-") and component.endswith("-page.ts"))
                ):
                    reason = "используйте cardFrame, cardStack или compactCardStack из glass.styles.ts"
                elif menu_rows and (
                    (role == menu_rows[0] and (corner_radius or group_gap or block_size))
                    or (role == menu_rows[1] and group_gap)
                ):
                    reason = "используйте menuStack и menuItem или choiceRow из action-menu.styles.ts"
                elif component != "action-menu.styles.ts" and (group_gap or block_size) and (
                    _ACTION_ITEM.search(role)
                    or (role == ".item" and component in {
                        "platform-menu.ts", "flows-canvas-context-menu.ts", "worktracker-board-picker.ts",
                    })
                ):
                    reason = "высоту и интервалы пунктов задаёт menuItem из action-menu.styles.ts"
                elif component != "filter-tag.ts" and (
                    ((track_size or corner_radius) and _FILTER_TAG.search(role))
                    or (group_gap and re.search(r"\.filter-group(?:\.[\w-]+)*$", role))
                ):
                    reason = "используйте renderFilterTag и filterGroupStyles из filter-tag.ts"
                elif path.suffix == ".ts" and (chip_size or corner_radius) and (
                    _SQUARE_THUMBNAIL.search(role) or (component == "tsd-entity-sheet.ts" and role == ".photo")
                ):
                    reason = "используйте thumbnail из thumbnail.styles.ts для размера и радиуса миниатюры"
                elif (chip_size or corner_radius) and (
                    _ICON_TILE.search(role)
                    or role.rsplit(" ", 1)[-1] in _COMPONENT_TILES.get(component, ())
                ):
                    reason = "используйте iconTile из icon-tile.styles.ts для размера и радиуса подложки"
                elif component != "motion.styles.ts" and (
                    (corner_radius and _SKELETON.search(role))
                    or (group_gap and _SKELETON_GROUP.search(role))
                    or (track_size and re.search(r"\.skeleton-(?:rows|conversation) > \.motion-skeleton$", role))
                ):
                    reason = "форму заглушек и интервалы группы задаёт skeletonStyles из motion.styles.ts"
                elif local_geometry and not base_styles and _KEY_HINT.search(role):
                    reason = "геометрию kbd задаёт baseStyles из platform-element/styles.ts"
                elif local_geometry and _STATUS_MARKER.search(role):
                    reason = "используйте statusDot или updateIndicator из badge.styles.ts"
                elif track_size and _METER_PART.search(role):
                    reason = "используйте progressStyles или compactProgressTrack из progress.ts"
                elif component == "flow-ui-conversation.styles.ts" and (
                    (role.endswith(".composer-file-chip button") and local_geometry)
                    or (role in {".composer-file-chip", ".composer .composer-file-chip"} and (local_geometry or tight))
                ):
                    reason = "метку вложения и кнопку удаления задают removableChip и chipRemove из chip.styles.ts"
                elif local_geometry and (
                    role in {".match-mode-btn", ".section-action-btn", ".image-toggle"}
                    or (component == "platform-zone-address-panel.ts" and role == ".collapse-btn")
                    or (component == "platform-trace-viewer.ts" and role == ".toggle")
                ):
                    reason = "используйте inlineIconAction из button.styles.ts"
                elif local_geometry and role.endswith((".feed-row .fbtns button", ".msg-action", ".local-share-pip-actions button", ".transcribe-btn")):
                    reason = "используйте общую геометрию команд из button.styles.ts"
                elif chip_size and _CHIP_REMOVE.search(role):
                    reason = "используйте chipRemove из chip.styles.ts"
                elif chip_size and _REMOVABLE_CHIP.search(role):
                    reason = "используйте removableChip из chip.styles.ts"
                elif local_geometry and round_frames and any(
                    role == frame or role.endswith(" " + frame) for frame in round_frames
                ):
                    reason = "используйте avatarFrame или roundTile для круглой подложки"
                elif local_geometry and (role == ".step-num" or (component, role) == ("llm-compaction-editor.ts", ".number")):
                    reason = "используйте stepNumberBadge из badge.styles.ts"
                elif local_geometry and role in {".ki-step-num", ".turn-count", ".step-count"}:
                    reason = "используйте countBadge из badge.styles.ts"
                elif local_geometry and (component, role) in {
                    ("platform-bottom-nav.ts", ".nav-tab-badge"),
                    ("flow-ui-memory-brains.ts", ".badge"),
                    ("platform-notification-manager.ts", ".badge"),
                }:
                    reason = "используйте overlayCountBadge из badge.styles.ts"
                elif storefront and local_geometry and role in {".ptag", ".pbadge"}:
                    reason = "используйте .store-badge из blocks/base.py"
                elif (local_geometry or corner_radius or block_size or group_gap) and (
                    _LABEL_BADGE.search(role) or role == _LABEL_ROLES.get(component)
                ):
                    reason = "используйте labelBadge, mutedBadge или outlinedBadge из badge.styles.ts"
                elif fixed and _COMPACT_BADGE.search(role):
                    reason = "требует countBadge или labelBadge вместо локальной высоты"
                elif tight and _COMMAND_GROUP.search(role):
                    reason = "требует зазор не меньше --toolbar-action-gap"
                else:
                    continue
                yield blocks.count("\n", 0, match.start()) + 1, f"{role} {reason}"
                break
        if "--control-radius-" in body and (radius := _FORM_RADIUS.search(body)):
            density = radius[1]
            for height in _FORM_HEIGHT.finditer(body):
                if height[1] != f"var(--control-height-{density})":
                    reason = f"для {density} используйте --control-height-{density} вместо {height[1]}"
                    yield blocks.count("\n", 0, match.start(1) + height.start(1)) + 1, reason
        if "width" not in body and "inline-size" not in body:
            continue
        if "height" not in body and "block-size" not in body:
            continue
        sizes = dict(_ICON_DIMENSION.findall(body))
        for width, height in (("width", "height"), ("inline-size", "block-size")):
            if width not in sizes or height not in sizes:
                continue
            x, y = sizes[width], sizes[height]
            layout = _ICON_LAYOUTS.get(x) if x == y and component.endswith(".ts") else None
            if x == y and not layout and not x.endswith("px"):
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
                    if layout:
                        reason = f"используйте {layout} из button.styles.ts вместо копии размеров"
                    elif x == y:
                        reason = "задайте размер команды токеном платформы"
                    else:
                        reason = f"требует одинаковые {width} и {height} ({x}, {y})"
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
    if _METRIC_CARD.search(role) or (component == "platform-metric-card.ts" and role == ".card"):
        return "используйте platform-metric-card или metricSurface из metric.styles.ts"
    if (
        _SHARED_MESSAGE.search(role)
        or (component, role) in {
            ("platform-schema-editor.ts", ".banner"),
            ("catalog-members-modal.ts", ".hint"),
            ("ai-analysis-modal.ts", ".submit-error"),
            ("entity-merge-modal.ts", ".warning"),
            ("flows-evaluation-transcript.ts", ".error-box"),
        }
        or (
            component in {"provider-balances.ts", "provider-network.ts"}
            and role.replace('"', "") in {
                ".notice", ".notice:not([role=alert])", ".notice[role=status]", ".notice[role=alert]", "[role=alert]",
            }
        )
    ):
        return "используйте общий стиль сообщения из records.styles.ts"
    expected = _SURFACES.get((component, role))
    if not expected and (
        _PILL.search(role) or _COMPACT_BADGE.search(role) or _ROUND_COMMAND.search(role)
        or _REMOVABLE_CHIP.search(role) or _CHIP_REMOVE.search(role)
        or role in {".pill", ".segment-wrap", ":host([toolbar])", ".btn.icon-only"}
    ):
        expected = "--radius-full"
    if not expected and (re.search(r"(?:^|[\s>+~])pre$", role) or role in {".build-log-tail", ".preview-code"}):
        # A code pane joined to a header shares its top corners with the parent.
        if value == "0 0 var(--radius-md) var(--radius-md)":
            return ""
        expected = "--radius-md"
    if not expected and (re.search(r"(?:^|[\s>+~])code:not\(pre code\)$", role) or role == "code"):
        expected = "--radius-inset"
    if not expected and (role == ".fu-upload" or _DROP_ZONE.search(role)):
        expected = "--radius-xl"
    if not expected and (_SQUARE_THUMBNAIL.search(role) or _THUMBNAIL.search(role)):
        expected = "--radius-sm"
    if not expected and _INLINE_MESSAGE.search(role):
        expected = "--radius-md"
    if not expected and role == ".link-url":
        expected = "--radius-md"
    if not expected and role == ".toast":
        expected = "--radius-xl"
    if not expected and _ACTION_ITEM.search(role):
        expected = "--radius-sm"
    if not expected and (_ACTION_MENU.search(role) or _OBJECT_CARD.search(role)):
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


_AUTO_COLUMNS = re.compile(
    r"""(?:grid-template-columns|gridTemplateColumns)\s*[:=]\s*['"`]?\s*repeat\(\s*auto-(?:fit|fill)\s*,\s*minmax\(\s*"""
)
_FIXED_TRACK = re.compile(r"(?:\d+(?:\.\d+)?|\.\d+)(?:px|rem|em)\s*,")


def radius_findings(
    source: str, rel: str, pattern: re.Pattern[str], scale: Mapping[str, str],
) -> Iterator[tuple[int, str]]:
    """Inspect declarations, including inline styles and styles in server-rendered HTML."""
    if not any(key in source for key in ("radius", "Radius", "--page-header-action-size", "width", "inline-size", "height", "block-size", "gap", "grid-template-columns", "gridTemplateColumns")):
        return
    css = re.sub(r"/\*.*?\*/", lambda m: "\n" * m[0].count("\n"), source, flags=re.S)
    path = Path(rel)
    # A Lit mixin such as ${graphFrame} isn't a CSS block. Preserve offsets
    # so the selector, value and line number still refer to the same rule.
    blocks = re.sub(r"\$\{[^{}`]*\}", lambda m: " " * len(m[0]), css) if path.suffix in {".ts", ".js", ".mjs"} else css
    if path != TOKEN_FILE and path.name != "page-header.ts":
        for override in re.finditer(r"--page-header-action-size\s*:", blocks):
            yield blocks.count("\n", 0, override.start()) + 1, "Размер команд шапки задаёт page-header"
    for grid in _AUTO_COLUMNS.finditer(css):
        if path.suffix == ".ts" or _FIXED_TRACK.match(css, grid.end()):
            remedy = "responsiveColumns из grid.styles.ts" if path.suffix == ".ts" else "min(100%, ширина) внутри minmax"
            yield css.count("\n", 0, grid.start()) + 1, f"Адаптивная сетка требует {remedy}"
    yield from _command_geometry_findings(blocks, path)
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
