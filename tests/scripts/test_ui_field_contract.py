"""Service templates must use the public field API and token ownership rules."""

import re
from pathlib import Path

import pytest

from scripts.gates.frontend import ui_canon_rules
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
