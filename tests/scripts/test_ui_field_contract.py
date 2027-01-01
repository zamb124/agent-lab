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
        ("page.ts", ".thumb-empty { border-radius: var(--radius-sm) }", True),
        ("page.ts", ".box { border-radius: var(--invented-radius) }", False),
        ("page.ts", ".row-commands[aria-expanded=true], .mark {border-radius:var(--radius-md)}", False),
        ("page.ts", ".action[aria-pressed] { border-radius: var(--radius-full) }", False),
        ("page.ts", ".action[aria-pressed] .thumb { border-radius: var(--radius-sm) }", True),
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
        ("page.ts", ".icon-btn { width: var(--dense-action-size); height: var(--dense-action-size) }", True),
        ("page.ts", ".close-btn { inline-size: 28px; block-size: 28px }", False),
        ("office-explorer-tree.ts", ".toggle { width: var(--space-6); height: var(--space-8) }", False),
        ("office-explorer-tree.ts", ".treeitem { border-radius: var(--radius-lg) }", False),
        ("platform-calendar.ts", ".event-compose-select { border-radius: var(--radius-md) }", False),
        ("page.ts", ".icon-btn { ${menuTrigger} width: 24px; height: 32px }", False),
        ("page.ts", ".icon-only { inline-size: var(--size); block-size: var(--other) }", False),
        ("page.ts", ".icon-only { inline-size: var(--size); block-size: var(--size) }", True),
        ("page.ts", ".icon-btn { height: 32.0px; width: 32px }", False),
        ("page.ts", ".foo { cursor:pointer; border-radius:var(--radius-full); width:34px; height:34px }", False),
        ("page.ts", ".dot { border-radius:var(--radius-full); width:8px; height:8px }", True),
        ("page.ts", ".header-actions { gap: 0 }", False),
        ("page.ts", ".toolbar, .log-actions { column-gap: 2px; }", False),
        ("page.ts", ".toolbar { gap: var(--toolbar-group-gap); }", True),
        ("page.ts", ".price-action { gap: 0 } .toolbar span { gap: 2px }", True),
        ("page.ts", ".icon-btn { width: 24px } .title { height: 16px }", True),
        ("page.ts", ".badge { width: 44px; height: 24px; border-radius: var(--radius-full) }", True),
        ("shop-orders-page.ts", ".card { border-radius: var(--radius-md) }", False),
        ("settings-page.ts", ".integration-card { border-radius: var(--radius-md) }", False),
        ("settings-page.ts", ".search-provider-card { border-radius: var(--radius-lg) }", True),
        ("knowledge-import-modal.ts", ".ki-type-card { border-radius: var(--radius-md) }", False),
        ("block.styles.ts", ".fu-block[data-selected='true'] { border-radius: var(--radius-sm) }", False),
        ("block.styles.ts", ".fu-tabs > nav button { border-radius: inherit }", True),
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
        ("flow-ui-conversation.styles.ts", ".composer-file-chip button { border-radius: var(--radius-md) }", False),
        ("core/api/integration_oauth_error_html.py", ".btn {border-radius:var(--control-radius,10px)}", True),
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
