"""Service templates must use the public field API and token ownership rules."""

import re
from pathlib import Path

import pytest

from scripts.gates.frontend import ui_canon_rules, ui_radii
from scripts.gates.frontend.ui_canon_rules import FIELD_RULE_IDS, RULES
from scripts.gates.kit import REPO_ROOT


def violations(template: str) -> list[str]:
    return [r.rule_id for r in RULES if r.rule_id in FIELD_RULE_IDS and re.search(r.pattern, template)]


@pytest.mark.parametrize(
    ("template", "rule"),
    [
        ('<input type="file">', "raw_controls"),
        ('<input data-canon="composer" type="file">', "raw_controls"),
        ('<input data-canon="composer" @click=${() => pick()} type = "FILE">', "raw_controls"),
        ('<input data-canon="composer" type=file>', "raw_controls"),
        ('<input data-canon="custom">', "raw_controls"),
        ('<textarea data-canon="scanner">', "raw_controls"),
        ('<input data-canon="search-as-you-type">', "raw_controls"),
        (".range { --platform-date-picker-value-size: 12px }", "control_tokens"),
        ('<select data-canon="composer">', "raw_controls"),
        ('<tag-input\n .tags=${labels}>', "tag_field_owner"),
        ('<platform-field mode="edit" type="password">', "field_contract"),
        ('<platform-switch size="sm" ?checked=${enabled}></platform-switch>', "field_contract"),
        ('<platform-field type="surprise">', "field_contract"),
        ('<platform-field mode="write">', "field_contract"),
        ('<platform-field input-type="query">', "field_contract"),
        ('<platform-field @change=${fn}></platform-field><platform-field mode="edit">', "field_contract"),
        ('<platform-field mode="edit" @change=${(e: CustomEvent<string>) => go(e)} .enumConfig=${x}>', "field_contract"),
        ('<platform-field mode="edit" @value-changed=${fn}>', "field_contract"),
        (".search { --field-pill-input-size: 11px }", "control_tokens"),
        ("style.setProperty('--platform-btn-height', size)", "control_tokens"),
        ('<meta content="user-scalable=no">', "control_tokens"),
    ],
)
def test_reject_field_override(template: str, rule: str) -> None:
    assert violations(template) == [rule]


def test_shared_indicators() -> None:
    rule = next(rule for rule in RULES if rule.rule_id == "raw_indicators")
    assert re.search(rule.pattern, '<meter max="5">')
    assert re.search(rule.pattern, "<progress>")
    assert not re.search(rule.pattern, "<progress-details>")


def test_accept_core_types_and_lit_bindings() -> None:
    path = REPO_ROOT / "core/frontend/static/lib/components/fields/platform-field.ts"
    definitions = path.read_text().split("const FIELD_TYPE_MAP:", 1)[1].split("};", 1)[0]
    keys = [m[1] for m in re.finditer(r"^\s+(\w+):", definitions, re.MULTILINE)]
    assert "string" in keys
    for key in keys:
        assert not violations(f'<platform-field mode="view" type="{key}">')
    assert not violations('<platform-field @change=${(e: CustomEvent<string>) => go(e)} mode="edit" input-type="password">')
    assert not violations('<platform-field .type=${key} .mode=${mode} @change=${fn}>')
    assert not violations('<platform-field-shell @change=${fn}>')
    assert not violations('${renderFileInput({ onChange: upload })}')
    assert not violations('<input type="text" data-canon="scanner">')


def test_tag_editor_has_one_owner(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ui_canon_rules, "REPO_ROOT", tmp_path)
    fields = tmp_path / "core/frontend/static/lib/components/fields"
    service = tmp_path / "apps/example/ui"
    fields.mkdir(parents=True)
    service.mkdir(parents=True)
    for target in (fields / "platform-field-array.ts", fields / "other.ts", service / "page.ts"):
        _ = target.write_text('html`<tag-input\n .tags=${labels}></tag-input>`')
    rule = next(r for r in RULES if r.rule_id == "tag_field_owner")
    assert {path.name for path, *_ in ui_canon_rules.iter_findings(rule)} == {"other.ts", "page.ts"}


def test_shared_style_ownership(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ui_canon_rules, "REPO_ROOT", tmp_path)
    first = tmp_path / "apps/one/ui"
    second = tmp_path / "apps/two/ui"
    first.mkdir(parents=True)
    second.mkdir(parents=True)
    body = "color: var(--text); display: flex; gap: 0; margin: 0; padding: 0;"
    _ = (first / "field.ts").write_text(f"css`.field {{ {body} }} .pill {{ {body} }}`")
    _ = (second / "data.ts").write_text(f"const sample = '.sample {{ {body} }}'")
    _ = (second / "small.css").write_text(".small { color: var(--text); }")
    rule = next(r for r in RULES if r.rule_id == "css_duplicates")
    assert ui_canon_rules.iter_findings(rule) == []
    _ = (second / "button.css").write_text(".button { " + body.replace("; ", ";\n") + " }")
    _ = (second / "page.html").write_text(f"<style>\n.row {{ {body} }}</style>")
    findings = ui_canon_rules.iter_findings(rule)
    assert {(path.name, line) for path, _, line, _ in findings} == {("button.css", 1), ("page.html", 2)}
    assert all("apps/one/ui/field.ts:1" in detail for _, _, _, detail in findings)


def test_radius_scale_in_apps_and_core(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ui_canon_rules, "REPO_ROOT", tmp_path)
    ui = tmp_path / "apps/example/ui"
    core = tmp_path / "core/frontend/static/assets/css"
    ui.mkdir(parents=True)
    core.mkdir(parents=True)
    _ = (ui / "page.ts").write_text(
        "css`\n.icon { border-radius: var(--radius-full); }\n.card { border-radius: 0 var(--radius-md) 7px; }`"
    )
    _ = (ui / "page.html").write_text("<style>.box { border-start-start-radius: .5rem; }</style>")
    for standalone in ui_radii.PUBLIC_STYLES:
        page = tmp_path / standalone
        page.parent.mkdir(parents=True, exist_ok=True)
        _ = page.write_text(".card { border-radius: var(--radius-lg, 14px) }")
    bundle = tmp_path / "apps/flows/bundles/example/flow.json"
    bundle.parent.mkdir(parents=True)
    _ = bundle.write_text('{"source": ".chip {color:var(--flow-ui-text);border-radius:19px}"}')
    _ = (ui.parent / "storefront.py").write_text('CSS = ".badge { border-radius: 99px; }"')
    _ = (core / "tokens.css").write_text(
        ":root { --radius-full: 9999px; --radius-md: 12px; --radius-lg: 16px; }\n.dot { border-radius: 50%; }\n"
        + ".sheet { border-radius: var(--radius-lg) 0; }\n.button { border-radius: 13px; }"
    )
    rule = next(r for r in RULES if r.rule_id == "css_radii")
    findings = ui_canon_rules.iter_findings(rule)
    assert {(path.name, line) for path, _, line, _ in findings} == {
        ("page.ts", 3), ("page.html", 1), ("tokens.css", 4), ("storefront.py", 1), ("flow.json", 1),
        *((path.name, 1) for path in ui_radii.PUBLIC_STYLES),
    }


def test_single_glyph_button_requires_icon_shape() -> None:
    rule = next(r for r in RULES if r.rule_id == "icon_button_shape")
    assert rule.rule_id in ui_canon_rules.STRICT_UI_RULE_IDS
    glyph = '<platform-icon name="edit"></platform-icon>'
    command = '<platform-button @click=${() => edit()}'
    assert re.search(rule.pattern, f"{command}>\n{glyph}\n</platform-button>")
    assert not re.search(rule.pattern, f"{command} icon-only>{glyph}</platform-button>")
    assert not re.search(rule.pattern, f"{command}>{glyph} Edit</platform-button>")
    assert re.search(rule.pattern, f'<button class="btn btn-ghost refresh">{glyph}</button>')
    assert not re.search(rule.pattern, f'<button class="btn btn-ghost icon-only">{glyph}</button>')
    assert not re.search(rule.pattern, f'<button class="btn btn-primary">{glyph} Save</button>')


def test_standalone_control_sizes_match_the_theme() -> None:
    tokens = REPO_ROOT / ui_radii.TOKEN_FILE
    scale = dict(re.findall(r"^\s*(--control-[\w-]+):\s*([^;]+);", tokens.read_text(), re.M))
    css = tokens.with_name("standalone-controls.css").read_text()
    fallbacks = re.findall(r"var\((--control-[\w-]+),\s*([^)]+)\)", css)
    assert {"--control-height", "--control-height-compact", "--control-min-tap-target"} <= {key for key, _ in fallbacks}
    for key, value in fallbacks:
        assert value == scale[key], key


def test_radius_table_matches_the_theme() -> None:
    text = (REPO_ROOT / ".cursor/rules/ui_radii.mdc").read_text()
    table = {m[1]: m[2] for m in re.finditer(r"^\| `(--[\w-]+)` \| `([^`]+)` \|", text, re.M)}
    scale = ui_radii.radius_scale((REPO_ROOT / ui_radii.TOKEN_FILE).read_text())
    assert scale
    assert table.keys() == scale.keys()
    for name, value in table.items():
        reference = re.fullmatch(r"var\((--[\w-]+)\)", scale[name])
        assert value == (scale[reference[1]] if reference else scale[name]), name


@pytest.mark.parametrize(
    ("file", "css", "valid"),
    [
        ("page.ts", ".chip { border-radius: var(--radius-full) }", True),
        ("page.ts", ".photo-thumb { border-radius: var(--radius-md) }", False),
        ("stock-tsd-run.ts", ".commit-thumb { border-radius: var(--radius-lg) }", True),
        ("stock-tsd-run.ts", ".commit-thumb { border-radius: var(--radius-sm) }", False),
        ("page.ts", ".thumb-empty { border-radius: var(--radius-sm) }", False),
        ("page.ts", ".thumb-empty { ${thumbnail(56)} color: var(--accent) }", True),
        ("page.ts", ".expected-img { border-radius: var(--radius-lg) }", False),
        ("page.ts", ".line-img { height: 32px }", False),
        ("page.ts", ".photo-add { width: 84px }", False),
        ("page.ts", ".photo-thumb.failed { width: calc(2 * var(--tsd-touch-min) + var(--space-2)) }", True),
        ("page.ts", ".thumb img { width: 100%; height: 100% }", True),
        ("page.ts", ".photo-picker { border-radius: var(--radius-lg) }", False),
        ("page.ts", ".box { border-radius: var(--invented-radius) }", False),
        ("page.ts", ".row-commands[aria-expanded=true], .mark {border-radius:var(--radius-md)}", False),
        ("page.ts", ".action[aria-pressed] { border-radius: var(--radius-full) }", False),
        ("page.css", ".action[aria-pressed] .thumb { border-radius: var(--radius-sm) }", True),
        ("tag-input.ts", ".tag::before { border-radius: var(--radius-lg) }", False),
        ("platform-work-item-board.ts", ".count { border-radius: var(--radius-sm) }", False),
        ("flow-ui-workspace.styles.ts", ".entry .options { border-radius: var(--radius-md) }", False),
        ("page.ts", ".row:focus-visible { border-radius: var(--radius-md) }", False),
        ("page.ts", ".row:focus-visible::after { border-radius: var(--radius-full) }", True),
        ("page.ts", ".chip:hover:not(:disabled) { border-radius: var(--radius-md) }", False),
        ("page.ts", "element.style.borderTopRightRadius = '17px'", False),
        ("page.ts", "element.style.borderEndStartRadius = 'var(--radius-sm)'", True),
        ("page.ts", ".box { border-radius: var(--flow-ui-radius-missing) }", False),
        ("shop-category-tree.ts", ".toggle { border-radius: var(--radius-sm) }", False),
        ("page.ts", ".edit-input { height: 26px; border-radius: var(--control-radius-dense) }", False),
        ("page.ts", ".action { border-radius: var(--control-radius-compact); min-height: 34px }", False),
        ("page.ts", ".action { border-radius: var(--control-radius-compact); min-height: var(--control-height-dense) }", False),
        ("page.ts", ".edit-input { block-size: var(--control-height-dense); border-radius: var(--control-radius-dense) }", True),
        ("page.ts", ".movebar { gap: 1px }", False),
        ("office-access-modal.ts", ".member-row .remove-btn { border-radius: var(--control-radius-dense) }", True),
        ("sync-message-composer.ts", ".emoji-popup button { border-radius: var(--radius-md) }", False),
        ("page.ts", ".section-action-btn { border-radius: var(--radius-md) }", False),
        ("page.ts", ".close-btn { border-radius: var(--radius-full) }", True),
        ("page.ts", ".toast { border-radius: var(--radius-full) }", False),
        ("flow-ui-model-picker.ts", ".search { border-radius: var(--flow-ui-radius-md) }", False),
        ("flow-ui-model-picker.ts", ".reveal { border-radius: var(--flow-ui-radius-md) }", False),
        ("llm-provider-status-strip.ts", ".provider-card { border-radius: var(--radius-md) }", False),
        ("platform-log-viewer.ts", ".log-copy-btn { border-radius: var(--radius-full) }", True),
        ("page.ts", ".chip:hover { border-radius: var(--radius-md) }", False),
        ("page.ts", ".chip .dot { border-radius: 50% }", True),
        ("page.ts", ".tag, .icon-btn { border-radius: var(--radius-sm) }", False),
        ("page.ts", ".card { border-radius: var(--radius-full) }", False),
        ("page.ts", ".card { border-radius: var(--radius-2xs) }", False),
        ("page.ts", ".menu { border-radius: var(--radius-sm) }", False),
        ("page.ts", ".tools .tile-action-menu { border-radius: var(--radius-md) }", False),
        ("page.ts", ".integrations-dropdown { border-radius: var(--radius-lg) }", True),
        ("page.ts", ".integrations-dropdown .dropdown-item { border-radius: var(--radius-lg) }", False),
        ("page.ts", ".menu-item { border-radius: var(--radius-sm) }", True),
        ("page.ts", ".menu-item .avatar { border-radius: var(--radius-full) }", True),
        ("page.ts", ".tooltip { border-radius: var(--radius-lg) }", False),
        ("page.ts", ".card { border-radius: var(--radius-sm) }", False),
        ("page.ts", ".panel { border-radius: var(--control-radius) }", False),
        ("page.ts", ".modal { border-radius: var(--radius-full) var(--radius-full) 0 0 }", False),
        ("page.ts", ".panel { border-radius: var(--platform-bottom-sheet-radius) var(--platform-bottom-sheet-radius) 0 0 }", True),
        ("tokens.css", ":root { --flow-ui-radius-full: var(--radius-md) }", False),
        ("tokens.css", ":root { --flow-ui-control-radius-dense: var(--radius-sm) }", False),
        ("tokens.css", ":root { --flow-ui-control-radius-dense: var(--control-radius-dense) }", True),
        (str(ui_radii.TOKEN_FILE), ":root { --btn-radius: var(--radius-md) }", False),
        (str(ui_radii.TOKEN_FILE), ":root { --sync-bubble-radius-grouped: var(--radius-inset) }", True),
        ("page.ts", ".card { border-radius: var(--radius-lg) }", True),
        ("apps/shop/api/storefront/blocks/base.py", ".store-badge { border-radius: var(--radius-full) }", True),
        ("apps/shop/api/storefront/blocks/base.py", ".pbadge { height: 18px }", False),
        ("apps/shop/api/storefront/blocks/base.py", ".store-action { border-radius: var(--radius-full) }", True),
        ("apps/shop/api/storefront/blocks/base.py", ".store-action { border-radius: var(--radius-md) }", False),
        ("apps/shop/api/storefront/blocks/catalog.py", ".compact .item .fav { width: 24px }", False),
        ("apps/shop/api/storefront/blocks/account.py", ".pbtn svg { height: 19px }", False),
        ("apps/shop/api/storefront/blocks/product.py", ".product-actions .fav { position: static }", True),
        ("checkout.py", ".amapbtn { border-radius: var(--radius-lg) }", False),
        ("checkout.py", ".amapbtn { border-radius: var(--radius-full) }", True),
        ("page.ts", ".panel { border-radius: var(--space-1) }", False),
        ("page.ts", ".panel { border-radius: var(--radius-missing) }", False),
        ("page.ts", ".panel { border-radius: var(--radius-lg, 16px) }", False),
        ("page.ts", ".panel { border-radius: var(--flow-ui-radius-lg, var(--radius-lg)) }", True),
        ("page.ts", ".panel { border-radius: var(--flow-ui-radius-lg, var(--radius-sm)) }", False),
        ("page.ts", ":host { --radius-sm: var(--radius-md) }", False),
        ("page.ts", "/* border-radius: 20px */ el.style.borderRadius = '7px'", False),
        ("page.ts", "/* border-radius: 20px */ el.style.borderRadius = 'var(--radius-sm)'", True),
        ("platform-field.ts", ":host([toolbar]) { --field-pill-radius: var(--control-radius) }", False),
        ("platform-field.ts", ":host([toolbar]) { --field-pill-compact-radius: var(--radius-full) }", True),
        ("platform-button.ts", ":host([toolbar]) button.btn { border-radius: inherit }", True),
        ("platform-button.ts", ":host([density='compact']) { --btn-radius: var(--control-radius) }", False),
        ("platform-segmented-control.ts", ":host([orientation='vertical']) .segment-wrap {border-radius:var(--radius-md)}", True),
        ("platform-segmented-control.ts", ".segment-wrap { border-radius: var(--radius-md) }", False),
        ("platform-price-chip.ts", ":host([detailed]) button { border-radius: var(--radius-md) }", True),
        ("price-action.styles.ts", ".price-action { border-radius: var(--radius-lg) }", False),
        ("styles.ts", "css`.btn:hover { color: red }`; css`border-radius: var(--radius-full);`", True),
        ("styles.ts", "css`.btn:hover { border-radius: var(--radius-full); }`", False),
        ("styles.ts", "css`.chip { ${baseStyles} border-radius: var(--radius-md); }`", False),
        ("styles.ts", "css`.chip { ${baseStyles} border-radius: var(--radius-full); }`", True),
        ("platform-map.ts", ".pm-route-modes button { border-radius: 0 }", False),
        ("platform-map.ts", ".pm-route-clear { border-radius: var(--radius-md) }", False),
        ("platform-map.ts", ".pm-route-legs { border-radius: var(--radius-lg) }", True),
        ("platform-calendar.ts", ".view-segment button { border-radius: inherit }", True),
        ("flow-ui-share-menu.ts", ".options { border-radius: var(--btn-radius) }", False),
        ("marketing-section.styles.ts", ".marketing-industry-links a { border-radius: 0 }", False),
        ("field-pill.styles.ts", ".field-pill-enum-chevron { border-radius: var(--radius-sm) }", False),
        ("page.ts", ".icon-btn { width: 30px; border-radius: var(--radius-full); height: 26px }", False),
        ("page.ts", ".close-btn { inline-size: 24px; block-size: 22px; border-radius: var(--radius-full) }", False),
        ("page.ts", ".icon-btn { height: 32px; width: 32px; border-radius: var(--radius-full) }", False),
        ("page.ts", ".icon-btn { width: var(--inline-action-size); height: var(--inline-action-size) }", False),
        ("page.ts", ".icon-btn { inline-size: var(--inline-action-target); block-size: var(--inline-action-target) }", False),
        ("platform-json-tree.ts", ".image-toggle { width: 24px }", False),
        ("platform-trace-viewer.ts", ".toggle { border-radius: var(--radius-full) }", False),
        ("sidebar.styles.ts", ".section-action-btn { height: 24px }", False),
        ("billing-admin-page.ts", ".match-mode-btn { min-width: 24px }", False),
        ("shop-builder-page.ts", ".feed-row .fbtns button { width: 24px }", False),
        ("platform-zone-address-panel.ts", ".collapse-btn { ${inlineIconAction} margin-inline-start: auto }", True),
        ("page.ts", ".icon-btn:hover { width: 32px }", False),
        ("page.ts", "button.send:disabled { height: 36px }", False),
        ("page.ts", ".actions .btn[aria-pressed=true] { min-height: 48px }", False),
        ("page.ts", ".icon-btn:hover .badge { width: 16px }", True),
        ("page.ts", "button:focus-visible::after { width: 100% }", True),
        ("page.ts", ".icon-btn { width: var(--regular-action-size); height: var(--regular-action-size) }", False),
        ("page.ts", ".back { width: var(--control-height); height: var(--control-height); border-radius: var(--radius-full); cursor: pointer }", False),
        ("page.ts", ".avatar { width: var(--regular-action-size); height: var(--regular-action-size) }", True),
        ("page.ts", ".icon-btn { ${regularIconAction} color: inherit }", True),
        ("page.ts", ".icon-btn { width: var(--dense-action-size); height: var(--dense-action-size) }", False),
        ("page.ts", ".icon-btn { inline-size: var(--toolbar-action-height); block-size: var(--toolbar-action-height) }", False),
        ("page.ts", ".icon-btn { ${toolbarIconAction} color: inherit }", True),
        ("page.ts", ".spacer { width: var(--toolbar-action-height); height: var(--toolbar-action-height) }", True),
        ("page.css", ".icon-btn { width: var(--dense-action-size); height: var(--dense-action-size) }", True),
        ("page.ts", ".close-btn { inline-size: 28px; block-size: 28px }", False),
        ("office-explorer-tree.ts", ".toggle { width: var(--space-6); height: var(--space-8) }", False),
        ("office-explorer-tree.ts", ".treeitem { border-radius: var(--radius-lg) }", False),
        ("platform-calendar.ts", ".event-compose-select { border-radius: var(--radius-md) }", False),
        ("page.ts", ".icon-btn { ${compactIconAction} width: 24px; height: 32px }", False),
        ("page.ts", ".icon-only { inline-size: var(--size); block-size: var(--other) }", False),
        ("page.ts", ".icon-only { inline-size: var(--size); block-size: var(--size) }", True),
        ("page.ts", ".icon-btn { height: 32.0px; width: 32px }", False),
        ("page.ts", ".foo { cursor:pointer; border-radius:var(--radius-full); width:34px; height:34px }", False),
        ("page.ts", ".dot { border-radius:var(--radius-full); width:8px; height:8px }", True),
        ("page.ts", ".ops { gap: 2px }", False),
        ("page.ts", ".tools { gap: 0.125rem var(--space-2) }", False),
        ("page.ts", ".row-actions { gap: var(--space-2) 3.5px !important }", False),
        ("page.ts", ".row-actions { gap: 0.25rem 4px }", True),
        ("page.ts", ".ops { ${actionRow} flex-wrap: wrap }", True),
        ("page.ts", ".panel pre { border-radius: 0 0 var(--radius-md) var(--radius-md) }", True),
        ("page.ts", ".preview > pre { border-radius: var(--radius-sm) }", False),
        ("page.ts", "pre { border-radius: var(--flow-ui-radius-md) }", True),
        ("page.ts", ".doc code:not(pre code) { border-radius: var(--radius-md) }", False),
        ("page.ts", ".doc pre code { border-radius: 0 }", True),
        ("page.ts", ".secret code { border-radius: var(--radius-md) }", True),
        ("page.ts", "label.member-row { border-radius: var(--radius-sm) }", False),
        ("page.ts", ".candidate-row { border-radius: var(--radius-lg) }", False),
        ("page.ts", ".members .member-row { border-radius: var(--radius-md) }", False),
        ("page.ts", ".member-row .chip { border-radius: var(--radius-full) }", True),
        ("page.ts", ".task-release-error { border-radius: var(--radius-lg) }", False),
        ("auth-modal.ts", ".error { border-radius: var(--radius-sm) }", False),
        ("page.ts", ".flows-vars-hint { border-radius: var(--radius-sm) }", False),
        ("page.ts", ".analysis-notice.compact { border-radius: var(--radius-md) }", False),
        ("page.ts", ".analysis-notice { ${inlineWarning} grid-column: 1 / -1 }", True),
        ("page.ts", ".analysis-notice .chip { border-radius: var(--radius-full) }", True),
        ("page.ts", ".note-preview-error { border-radius: var(--radius-lg) }", False),
        ("platform-schema-editor.ts", ".banner { border-radius: var(--radius-md) }", False),
        ("provider-balances.ts", ".notice[role=status] { border-radius: var(--radius-lg) }", False),
        ("provider-network.ts", '[role="alert"] { border-radius: var(--radius-md) }', False),
        ("provider-network.ts", "[role=alert] .btn { border-radius: var(--radius-full) }", True),
        ("office-file-details-panel.ts", ".missing-banner { border-radius: var(--radius-lg) }", False),
        ("page.ts", ".info-banner { border-radius: var(--radius-md) }", False),
        ("page.ts", ".info-box { border-radius: var(--radius-lg) }", False),
        ("page.ts", ".mcp-test-feedback[role=status] { border-radius: var(--radius-md) }", False),
        ("page.ts", ".mcp-picker-test-feedback { border-radius: var(--radius-md) }", False),
        ("page.ts", ".mail-html-banner { border-radius: var(--radius-md) }", False),
        ("catalog-members-modal.ts", ".hint { border-radius: var(--radius-sm) }", False),
        ("page.ts", ".info-box .icon { border-radius: var(--radius-full) }", True),
        ("page.ts", ".fu-block-error { border-radius: var(--flow-ui-radius-md) }", True),
        ("page.ts", ".info-banner .chip { border-radius: var(--radius-full) }", True),
        ("page.ts", ".nav-badge { height: 18px }", False),
        ("page.ts", ".day-count { border-radius: var(--radius-md) }", False),
        ("page.ts", ".status-badge { ${labelBadge} min-block-size: 1.4rem; }", False),
        ("platform-user-chip.ts", ':host([size="md"]) .avatar { width: 32px }', False),
        ("platform-user-info-modal.ts", ".avatar-lg { border-radius: 50% }", False),
        ("platform-mail-modal.ts", ".thread-preview-item .msg-avatar { height: 28px }", False),
        ("platform-mail-modal.ts", ".msg-avatar { ${roundTile(36)} margin-top: 2px }", True),
        ("block.styles.ts", ".fu-avatar img, .fu-avatar .initials { width: 40px }", False),
        ("page.ts", ".step-num { min-height: 28px }", False),
        ("page.ts", ".step-num { ${stepNumberBadge} }", True),
        ("llm-compaction-editor.ts", ".number { width: var(--space-6) }", False),
        ("page.ts", ".number { width: var(--space-6) }", True),
        ("page.ts", ".turn-count { min-width: 1.5rem }", False),
        ("page.ts", ".ki-step-num { height: 18px }", False),
        ("block.styles.ts", ".step-count { border-radius: var(--flow-ui-radius-full) }", False),
        ("platform-bottom-nav.ts", ".nav-tab-badge { height: 16px }", False),
        ("platform-notification-manager.ts", ".badge { min-width: 17px }", False),
        ("flow-ui-memory-brains.ts", ".badge { border-radius: var(--radius-full) }", False),
        ("flow-ui-memory-brains.ts", ".badge { ${overlayCountBadge} top: -2px }", True),
        ("entities-page.ts", ".entity-type-badge { min-height: 26px }", False),
        ("platform-calendar.ts", ".event-badge { min-height: 16px }", False),
        ("page.ts", ".outbox-count { height: 26px }", False),
        ("page.ts", ".node-run-result-change-badge { height: 16px }", False),
        ("page.ts", ".tab-count { ${countBadge} background: var(--accent) }", True),
        ("page.ts", ".status-badge platform-icon { height: 12px }", True),
        ("sync-message-composer.ts", ".mention-popup { border-radius: var(--radius-md) }", False),
        ("sync-message-composer.ts", ".mention-popup .item { border-radius: var(--radius-md) }", False),
        ("platform-map.ts", ".pm-suggest { border-radius: var(--radius-md) }", False),
        ("platform-map.ts", ".pm-suggest-item { border-radius: var(--radius-md) }", False),
        ("platform-calendar.ts", ".attendees-dropdown { border-radius: var(--radius-md) }", False),
        ("platform-calendar.ts", ".attendee-option { border-radius: var(--radius-md) }", False),
        ("tracing-page.ts", ".suggest { border-radius: var(--radius-md) }", False),
        ("tracing-page.ts", ".suggest-item { border-radius: var(--radius-md) }", False),
        ("networkle-shared.styles.ts", ".typeahead .results { border-radius: var(--radius-md) }", False),
        ("networkle-shared.styles.ts", ".typeahead .result-row { border-radius: var(--radius-md) }", False),
        ("sync-message-composer.ts", ".emoji-popup { border-radius: var(--radius-md) }", False),
        ("page.ts", ".file-chip { height: 34px }", False),
        ("page.ts", ".file-chip { max-width: 100% }", True),
        ("page.ts", ".att-chip-remove { width: var(--inline-action-size) }", False),
        ("page.ts", ".file-remove { border-radius: var(--radius-md) }", False),
        ("page.ts", ".attendee-tag-remove { inline-size: 24px }", False),
        ("page.ts", ".file-chip .icon { width: 18px }", True),
        ("page.ts", ".event-compose-attachment { border-radius: var(--radius-sm) }", False),
        ("page.ts", ".event-compose-attachment { max-width: min(320px, 100%) }", True),
        ("sync-message-composer.ts", ".att { border-radius: var(--radius-sm) }", False),
        ("sync-message-composer.ts", ".voice-draft-remove { border-radius: var(--radius-md) }", False),
        ("knowledge-import-modal.ts", ".ki-file-remove { border-radius: var(--radius-lg) }", False),
        ("flows-tool-list.ts", ".symbol { height: 32px }", False),
        ("work-item-notes.ts", ".relation-icon { width: var(--control-height) }", False),
        ("public-search.styles.ts", ".site-icon { border-radius: var(--radius-sm) }", False),
        ("public-search.styles.ts", ".answer-mark { width: var(--space-8) }", False),
        ("public-search.styles.ts", ".answer-mark platform-icon { height: 16px }", True),
        ("platform-empty-state.ts", ".icon { border-radius: var(--radius-lg) }", False),
        ("platform-empty-state.ts", ":host([compact]) .icon { width: 36px }", False),
        ("page.ts", ".motion-skeleton { border-radius: var(--radius-md) }", False),
        ("page.ts", ".skeleton .motion-skeleton:first-child { border-bottom-left-radius: var(--radius-sm) }", False),
        ("page.ts", ".skeleton-rows > .motion-skeleton { height: 48px }", False),
        ("page.ts", ".skeleton-conversation { gap: var(--space-4) }", False),
        ("page.ts", ".skeleton-conversation { padding: var(--space-3) }", True),
        ("page.ts", ".motion-skeleton .thumbnail { border-radius: var(--radius-sm) }", True),
        ("motion.styles.ts", ".motion-skeleton { border-radius: var(--radius-md) }", True),
        ("page.ts", ".card-type-icon { border-radius: var(--radius-full) }", False),
        ("page.ts", ".picker-icon { width: 44px }", False),
        ("page.ts", ".product-nav-card-icon { width: 36px; object-fit: contain }", True),
        ("page.ts", ".mcp-picker-tools-grid .lib-card-icon { height: 36px }", False),
        ("page.ts", ".card .node-icon-wrap { block-size: 38px }", False),
        ("page.ts", ".panel-icon { ${iconTile(40)} border-top-left-radius: var(--radius-md) }", False),
        ("page.ts", ".task-icon { ${iconTile(48)} color: var(--accent) }", True),
        ("page.ts", ".picker-icon img { width: 100%; border-radius: inherit }", True),
        ("page.ts", ".icon-btn { border-radius: var(--radius-full) }", True),
        ("page.ts", ".mobile-product-card { border-radius: var(--radius-md) }", False),
        ("page.ts", "grid-template-columns: repeat(auto-fit, minmax(240px, 1fr))", False),
        ("page.ts", "grid-template-columns: repeat(auto-fill, minmax(min(100%, 12rem), 1fr))", False),
        ("page.ts", "${responsiveColumns('auto-fill', 12, 'rem')}", True),
        ("page.py", "grid-template-columns:repeat(auto-fill,minmax(12.5rem,1fr))", False),
        ("page.py", "grid-template-columns:repeat(auto-fit,minmax(min(100%,240px),1fr))", True),
        ("page.js", "gridTemplateColumns = 'repeat(auto-fit, minmax(16em, 1fr))'", False),
        ("page.ts", "grid-template-columns: repeat(2, minmax(0, 1fr))", True),
        ("page.ts", ".subject-card { border-radius: var(--radius-full) }", False),
        ("page.ts", ".subject-card { border-radius: var(--radius-lg) }", True),
        ("scope-stamp.ts", "[data-scope-stamp] { min-height: 28px }", False),
        ("page.ts", ".status-pill { gap: 6px }", False),
        ("page.ts", ".status-pill { color: var(--warning) }", True),
        ("page.ts", ".stage-chip { block-size: 30px }", False),
        ("platform-work-item-preview.ts", ".pill { border-radius: var(--radius-full) }", False),
        ("flows-evaluation-page.ts", ".pill { height: 28px }", False),
        ("crawl-report-table.ts", ".status { border-top-left-radius: var(--radius-sm) }", False),
        ("crawl-report-table.ts", ".status::before { background: currentColor }", True),
        ("page.ts", ".status .dot-label { gap: 4px }", True),
        ("page.ts", ".grant-role { height: 24px }", False),
        ("page.ts", ".role-tag { border-radius: var(--radius-full) }", False),
        ("page.ts", ".scope-tag { ${mutedBadge} border: 1px solid }", True),
        ("page.ts", ".ptag svg { width: 14px }", True),
        ("page.ts", ".bchip .x { height: 12px }", False),
        ("page.ts", ".lot-badge, .wave-state { min-height: 18px }", False),
        ("platform-user-info-modal.ts", ".role-chip { height: 22px }", False),
        ("page.ts", ".filter-tag { min-height: 34px }", False),
        ("page.ts", ".filter-chip.active { border-radius: var(--radius-full) }", False),
        ("page.ts", ".filter-group.spaced { gap: 2px }", False),
        ("page.ts", ".filter-group .filter-tag { flex: 1 1 auto }", True),
        ("page.ts", ".filter-tag platform-icon { height: 14px }", True),
        ("filter-tag.ts", ".category-list > .filter-tag { border-radius: var(--radius-md) }", True),
        ("filter-tag.ts", ".category-list > .filter-tag { border-radius: var(--radius-full) }", False),
        ("page.ts", ".category-list > .filter-tag { border-radius: var(--radius-md) }", False),
        ("landing-header.ts", ".mobile-menu-panel { border-radius: var(--radius-xl) }", False),
        ("filter-tag.ts", ".filter-tag { border-radius: var(--radius-full) }", True),
        ("sync-guide-picker.ts", "button { min-height: 44px }", False),
        ("platform-command-palette.ts", ".item { min-height: 28px }", False),
        ("platform-command-palette.ts", ".results { min-height: 0 }", True),
        ("platform-service-switcher-sheet.ts", ".company-picker-list { row-gap: 8px }", False),
        ("office-catalog-picker-sheet.ts", ".item { border-radius: var(--radius-lg) }", False),
        ("access-page.ts", ".picker-item { gap: var(--space-3) }", False),
        ("access-page.ts", ".picker-item > span { gap: var(--space-2) }", True),
        ("page.ts", ".menu-item { min-height: 28px }", False),
        ("page.ts", ".dropdown-item { gap: 3px }", False),
        ("platform-menu.ts", ".item { block-size: 30px }", False),
        ("page.ts", ".menu-item .hint { gap: 4px }", True),
        ("page.ts", ".tools { --page-header-action-size: 32px }", False),
        ("page-header.ts", ".header { --page-header-action-size: var(--toolbar-action-height) }", True),
        ("page.ts", ".tools { gap: var(--page-header-action-size) }", True),
        ("flows-editor-header.ts", ".employee-chip { height: 32px }", False),
        ("flows-editor-header.ts", ".problems-btn { border-radius: var(--radius-full) }", False),
        ("page.ts", ".header-actions { gap: 0 }", False),
        ("page.ts", ".metric-grid .metric { border-radius: var(--radius-sm) }", False),
        ("page.ts", ".kpi { border-radius: var(--radius-md) }", False),
        ("page.ts", ".pulse-stat { border-radius: var(--radius-2xl) }", False),
        ("page.ts", ".summary-item { border-radius: var(--radius-sm) }", False),
        ("page.ts", ".ki-summary-card { ${metricSurface} gap: var(--space-1); }", True),
        ("page.ts", ".metric .label { border-radius: var(--radius-full) }", True),
        ("block.styles.ts", ".fu-metric { border-radius: var(--flow-ui-radius-md) }", True),
        ("block.styles.ts", ".fu-metric { border-radius: var(--flow-ui-radius-lg) }", False),
        ("page.ts", ".search kbd { border-radius: var(--radius-sm) }", False),
        ("styles.ts", 'kbd[slot="suffix"] { min-height: 26px }', False),
        ("page.ts", ".search:focus-within kbd { display: none }", True),
        ("page.ts", ".status-dot { height: 7px }", False),
        ("page.ts", ".hero-status .dot { border-radius: 50% }", False),
        ("page.ts", ".rank-state::before { inline-size: 8px }", False),
        ("page.ts", ".reload-dot { width: var(--space-2) }", False),
        ("page.ts", ".status-dot { background: var(--success) }", True),
        ("page.ts", ".swatch { width: 40px; height: 40px; border-radius: 50% }", True),
        ("page.ts", ".dot::before { border-radius: inherit }", True),
        ("page.ts", ".neighbor-confidence-track { height: 8px }", False),
        ("page.ts", ".neighbor-strength-fill { border-radius: var(--radius-full) }", False),
        ("page.ts", ".bar-track { height: 5px }", False),
        ("page.ts", ".progress-track[data-tone=success] > span { border-radius: var(--radius-md) }", False),
        ("page.ts", ".bar-cell.running .progress-track { animation: pulse 1s infinite }", True),
        ("page.ts", ".tl-track { height: 8px }", True),
        ("page.ts", ".usage .progress-track { block-size: 4px }", False),
        ("page.ts", ".progress-track { height: var(--space-2) }", False),
        ("page.ts", ".progress-track > span { border-radius: var(--radius-xs) }", False),
        ("page.ts", ".progress-track { flex: 1 }", True),
        ("progress.ts", ".progress-track { block-size: 6px; border-radius: var(--radius-full) }", True),
        ("page.ts", ".ki-dropzone { border-radius: var(--radius-lg) }", False),
        ("page.ts", ".drop-zone { border-radius: var(--radius-md) }", False),
        ("page.ts", ".dropzone-panel { border-radius: var(--radius-xl) }", True),
        ("block.styles.ts", ".fu-upload { border-radius: var(--flow-ui-radius-lg) }", False),
        ("block.styles.ts", ".fu-upload { border-radius: var(--flow-ui-radius-xl) }", True),
        ("file-drop-zone.ts", ".file-drop-target { border-radius: var(--radius-lg) }", False),
        ("file-drop-zone.ts", ".drop-zone { border-radius: inherit }", True),
        ("page.ts", ".toolbar, .log-actions { column-gap: 2px; }", False),
        ("page.ts", ".toolbar { gap: var(--toolbar-group-gap); }", True),
        ("page.ts", ".price-action { gap: 0 } .toolbar span { gap: 2px }", True),
        ("page.ts", ".icon-btn { width: 24px } .title { height: 16px }", True),
        ("page.ts", ".badge { width: 44px; height: 24px; border-radius: var(--radius-full) }", True),
        ("shop-orders-page.ts", ".card { border-radius: var(--radius-md) }", False),
        ("shop-settings-page.ts", ".card { border-radius: var(--radius-lg) }", False),
        ("page.ts", ".table-wrap { border-radius: var(--radius-md) }", False),
        ("page.ts", ".records-table-scroll { border-radius: var(--radius-xl) }", False),
        ("page.ts", ".records-table tr { border-radius: var(--radius-lg) }", False),
        ("page.ts", ".table-wrap .badge { border-radius: var(--radius-full) }", True),
        ("page.ts", ".members-list { gap: var(--space-1) }", False),
        ("page.ts", ".member-row:hover { border-radius: var(--radius-md) }", False),
        ("page.ts", ".candidate-row { height: 36px }", False),
        ("page.ts", ".candidate-list { max-height: 16rem }", True),
        ("page.ts", ".member-row button { height: var(--control-height) }", True),
        ("records.styles.ts", ".member-row { border-radius: var(--radius-md) }", True),
        ("page.ts", ".type-card { border-radius: var(--radius-lg) }", False),
        ("page.ts", ".type-card .avatar { border-radius: var(--radius-full) }", True),
        ("settings-page.ts", ".integration-card { border-radius: var(--radius-md) }", False),
        ("settings-page.ts", ".search-provider-card { border-radius: var(--radius-lg) }", True),
        ("knowledge-import-modal.ts", ".ki-type-card { border-radius: var(--radius-md) }", False),
        ("block.styles.ts", ".fu-block[data-selected='true'] { border-radius: var(--radius-sm) }", False),
        ("flow-ui-workspace-repository.ts", ".repository button { inline-size: 34px }", False),
        ("platform-switch.ts", ".track { width: 40px }", False),
        ("platform-switch.ts", ".track::after { border-radius: 50% }", False),
        ("block.styles.ts", ".fu-switch-track { height: 22px }", False),
        ("block.styles.ts", ".fu-switch-track { --_switch-accent: var(--flow-ui-accent) }", True),
        ("block.styles.ts", ".fu-tabs > nav button { border-radius: inherit }", True),
        ("block.styles.ts", ".fu-tabs > nav { gap: 2px }", False),
        ("flow-ui-share-menu.ts", ".options { border-radius: var(--radius-full) }", False),
        ("platform-calendar.ts", ".view-segment { height: var(--toolbar-action-height) }", True),
        ("model-ranking.styles.ts", ".ranking .score-filter { gap: 0 }", False),
        ("platform-markdown-editor.ts", ".mode-switch { border-radius: var(--radius-md) }", False),
        ("page.ts", ".options { gap: var(--space-2) }", True),
        ("worktracker-list.styles.ts", "::slotted(.wt-list-row[selected]) { border-radius: var(--radius-md) }", False),
        ("worktracker-list.styles.ts", "::slotted(.wt-list-row) { border-radius: var(--radius-md) }", True),
        ("flow-card.ts", ":host([collapsed]) .flow-card { border-radius: var(--radius-lg) }", True),
        ("entities-page.ts", "@media (width < 700px) { .entity-card-item { border-radius: var(--radius-md) } }", False),
        ("platform-picker-card.ts", ":host([row]) { border-radius: var(--radius-xl) }", False),
        ("stock-tsd-home-page.ts", ".task-card { border-radius: var(--radius-2xl) }", False),
        ("wiki-page-access-modal.ts", ".link-url { border-radius: var(--radius-sm) }", False),
        ("office-access-modal.ts", ".link-url { border-radius: var(--radius-md) }", True),
        ("sync-chat-header.ts", ".menu-flyout { border-radius: var(--radius-md) }", False),
        ("sync-message-bubble.ts", ".reaction-pending-emoji { border-radius: var(--radius-md) }", False),
        ("geo-route-lab-page.ts", ".map-tools, .map-modes { border-radius: var(--radius-lg) }", False),
        ("platform-button.ts", ":host([icon-only]) button { border-radius: inherit }", True),
        ("platform-button.ts", ":host([icon-only]) button { border-radius: var(--radius-full) }", False),
        ("flow-ui-conversation.styles.ts", ".composer .composer-file-chip { gap: 0 }", False),
        ("flow-ui-conversation.styles.ts", ".composer-file-chip button { min-width: 28px }", False),
        ("flow-ui-conversation.styles.ts", ".task .msg-action { height: 32px }", False),
        ("sync-call-overlay-modal.ts", ".local-share-pip-actions button { min-width: 36px }", False),
        ("sync-message-bubble.ts", ".transcribe-btn { min-height: 32px }", False),
        ("transcription-action.ts", ".transcribe-btn { color: inherit }", True),
        ("flow-ui-conversation.styles.ts", ".composer-file-chip button { border-radius: var(--radius-md) }", False),
        ("core/api/integration_oauth_error_html.py", ".btn {border-radius:var(--control-radius,10px)}", False),
        ("core/frontend/static/assets/css/standalone-controls.css", "button {border-radius:var(--control-radius,10px)}", True),
        ("core/frontend/static/assets/css/standalone-controls.css", "button {border-radius:var(--control-radius,12px)}", False),
        ("core/api/integration_oauth_error_html.py", ".btn {border-radius:var(--control-radius,12px)}", False),
    ],
)
def test_radius_roles(file: str, css: str, valid: bool) -> None:
    scale = ui_radii.radius_scale((REPO_ROOT / ui_radii.TOKEN_FILE).read_text())
    pattern = re.compile(ui_radii.RADIUS_PATTERN)
    errors = list(ui_radii.radius_findings(css, file, pattern, scale))
    assert (not errors) == valid, errors


def test_ui_sources_are_local_to_one_scan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ui_canon_rules, "REPO_ROOT", tmp_path)
    ui = tmp_path / "apps/example/ui"
    (ui / "vendor").mkdir(parents=True)
    page = ui / "page.ts"
    _ = page.write_text("before")
    (ui / "vendor/ignored.js").touch()
    (ui / "page.css").touch()
    sources = ui_canon_rules.UiSources()
    assert sources.files("apps") == (page,)
    assert sources.styles == (ui / "page.css",)
    assert sources.read(page) == "before"
    _ = page.write_text("after")
    extra = ui / "extra.mjs"
    extra.touch()
    assert sources.read(page) == "before"
    assert sources.files("apps") == (page,)
    fresh = ui_canon_rules.UiSources()
    assert fresh.files("apps") == (extra, page)
    assert fresh.read(page) == "after"


def test_accent_contrast_respects_rule_boundaries() -> None:
    rule = next(item for item in RULES if item.rule_id == "accent_contrast")
    pattern = re.compile(rule.pattern)
    assert pattern.search(".save { background: var(--accent); padding: 1em; color: var(--text-primary) }")
    assert pattern.search(".badge { color: white; background-color: var(--accent); }")
    assert not pattern.search(".save { background: var(--accent); color: var(--text-on-accent) }")
    assert not pattern.search(".a { background: var(--accent) } .b { color: white }")
    assert not pattern.search(".a { background: var(--accent); border-color: white }")
