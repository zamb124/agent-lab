#!/usr/bin/env python3
"""CI gates #30-33: UI Kit Documentation System (UIKDS) catalog ↔ filesystem."""

from __future__ import annotations

import re
import sys
from collections.abc import Callable
from pathlib import Path

import yaml
from pydantic import TypeAdapter

from core.types import JsonObject
from scripts.gates.frontend.ui_canon_rules import blank_comments, blank_string_literals
from scripts.gates.kit import REPO_ROOT as ROOT

DS_ROOT = ROOT / "tests" / "ui" / "design-system"
CATALOG_PATH = DS_ROOT / "catalog.yaml"
MANIFEST_SCHEMA_PATH = DS_ROOT / "manifest.schema.json"
LIB_COMPONENTS = ROOT / "core" / "frontend" / "static" / "lib" / "components"

REQUIRED_FILES = ("README.md", "README.en.md", "manifest.yaml", "playwright.spec.py")
FORBIDDEN_README_BOILERPLATE = (
    "задачи, закреплённой его именем",
    "когда нужен единый платформенный компонент этой задачи",
    "Ориентируйтесь на нативную семантику",
    "Проверяйте вариант в playground на узкой ширине",
    "the task represented by its name",
    "when this task needs the shared platform component",
    "Follow native semantics",
    "Check the variant in the playground at a narrow viewport",
)
REQUIRED_RU_SECTIONS = (
    "## Назначение",
    "## Когда использовать",
    "## Когда не использовать",
    "## Варианты и состояния",
    "## Клавиатура и доступность",
    "## Мобильные устройства",
    "## Короткий пример",
    "## Визуальная демонстрация",
)
REQUIRED_EN_SECTIONS = (
    "## Purpose",
    "## When to use",
    "## When not to use",
    "## Variants and states",
    "## Keyboard and accessibility",
    "## Mobile",
    "## Short example",
    "## Visual demonstration",
)

_DEFINE_RE = re.compile(
    r"customElements\.define\s*\(\s*['\"](platform-[a-z0-9-]+)['\"]",
    re.MULTILINE,
)

ERRORS: list[str] = []
_JSON_OBJECT_ADAPTER: TypeAdapter[JsonObject] = TypeAdapter(JsonObject)
_YAML_LOAD: Callable[[str], object] = yaml.safe_load


def fail(message: str) -> None:
    ERRORS.append(message)


def _load_manifest_schema() -> JsonObject:
    return _JSON_OBJECT_ADAPTER.validate_json(MANIFEST_SCHEMA_PATH.read_text(encoding="utf-8"))


def _validate_manifest_schema(manifest: JsonObject, schema: JsonObject, path: Path) -> None:
    required = schema.get("required")
    if not isinstance(required, list):
        raise ValueError("manifest schema missing required list")
    for key in required:
        if key not in manifest:
            fail(f"{path}: manifest.yaml missing required key {key!r}")


def _discover_registered_components() -> set[str]:
    names: set[str] = set()
    for path in sorted(p for g in ("*.js", "*.ts") for p in LIB_COMPONENTS.rglob(g)):
        text = path.read_text(encoding="utf-8")
        for match in _DEFINE_RE.finditer(text):
            names.add(match.group(1))
    if not names:
        fail("no platform-* customElements.define found under core/frontend/static/lib/components")
    return names


def _load_catalog() -> JsonObject:
    if not CATALOG_PATH.is_file():
        fail(f"missing catalog: {CATALOG_PATH}")
        return {"components": []}
    raw = _YAML_LOAD(CATALOG_PATH.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        fail("catalog.yaml root must be a mapping")
        return {"components": []}
    return _JSON_OBJECT_ADAPTER.validate_python(raw)


def contract_issue(entry: Path) -> str | None:
    """Проверяем явные заглушки L1, в том числе при импорте браузерной спеки."""
    pending = [entry.resolve()]
    seen: set[Path] = set()
    has_check = False
    while pending:
        path = pending.pop()
        if path in seen:
            continue
        seen.add(path)
        if not path.is_file():
            return f"missing contract or imported spec {path.name}"
        source = blank_comments(path.read_text(encoding="utf-8"))
        for match in re.finditer(r"""^\s*import\s+['"](\.[^'"]+\.spec\.[jt]s)['"]""", source, re.M):
            pending.append((path.parent / match[1]).with_suffix(".ts").resolve())
        code = blank_string_literals(source)
        if re.search(r"\b(?:it|describe|test)\.(?:skip|only)\s*\(", code):
            return f"focused or skipped suite in {path.name}"
        if re.search(r"\b(?:it|test)\s*\(", code) and re.search(
            r"\b(?:assert\.|expect\s*\((?!\s*customElements\.get\s*\())", code
        ):
            has_check = True
    return None if has_check else "missing L1 assertion beyond custom element registration"


def main() -> int:
    schema = _load_manifest_schema()
    catalog = _load_catalog()
    entries = catalog.get("components")
    if not isinstance(entries, list):
        fail("catalog.yaml components must be a list")
        return 1

    catalog_by_name: dict[str, JsonObject] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            fail("catalog entry must be a mapping")
            continue
        component = entry.get("component")
        if not isinstance(component, str) or not component.startswith("platform-"):
            fail(f"catalog entry invalid component: {component!r}")
            continue
        if component in catalog_by_name:
            fail(f"catalog.yaml duplicate component: {component}")
        catalog_by_name[component] = entry

    registered = _discover_registered_components()

    # Gate #30: every registered platform-* → design-system folder
    for component in sorted(registered):
        folder = DS_ROOT / "components" / component
        if not folder.is_dir():
            fail(f"#30 missing design-system folder for {component}: {folder}")

    # Gate #31: required files + manifest schema
    for component in sorted(catalog_by_name):
        folder = DS_ROOT / "components" / component
        if not folder.is_dir():
            continue
        for filename in REQUIRED_FILES:
            if not (folder / filename).is_file():
                fail(f"#31 {component}: missing {filename}")
        for filename, headings in (
            ("README.md", REQUIRED_RU_SECTIONS),
            ("README.en.md", REQUIRED_EN_SECTIONS),
        ):
            readme_path = folder / filename
            if not readme_path.is_file():
                continue
            readme_text = readme_path.read_text(encoding="utf-8")
            for heading in headings:
                if heading not in readme_text:
                    fail(f"#31 {component}: {filename} missing {heading!r}")
            for phrase in FORBIDDEN_README_BOILERPLATE:
                if phrase in readme_text:
                    fail(f"#31 {component}: {filename} contains boilerplate phrase {phrase!r}")
        manifest_path = folder / "manifest.yaml"
        if manifest_path.is_file():
            manifest_raw = _YAML_LOAD(manifest_path.read_text(encoding="utf-8"))
            if not isinstance(manifest_raw, dict):
                fail(f"#31 {component}: manifest.yaml must be a mapping")
            else:
                manifest = _JSON_OBJECT_ADAPTER.validate_python(manifest_raw)
                _validate_manifest_schema(manifest, schema, manifest_path)
                manifest_component = manifest.get("component")
                if manifest_component != component:
                    fail(f"#31 {component}: manifest component mismatch ({manifest_component!r})")

    # Gate #32: catalog ↔ filesystem sync, no orphans
    components_dir = DS_ROOT / "components"
    if components_dir.is_dir():
        for child in sorted(p for p in components_dir.iterdir() if p.is_dir() and not p.name.startswith("_")):
            if child.name not in catalog_by_name:
                fail(f"#32 orphan design-system folder not in catalog.yaml: {child.name}")
            if child.name not in registered:
                fail(f"#32 orphan folder for unregistered component: {child.name}")

    for component in sorted(catalog_by_name):
        if component not in registered:
            fail(f"#32 catalog entry for unregistered component: {component}")

    # Gate #33: all entries require L1. Production additionally requires the L2 pair.
    for component, entry in sorted(catalog_by_name.items()):
        folder = DS_ROOT / "components" / component
        contracts = entry.get("contracts")
        if not isinstance(contracts, list) or not contracts:
            fail(f"#33 {component}: missing contracts in catalog.yaml")
            continue
        visited: set[Path] = set()
        for contract in contracts:
            if not isinstance(contract, str) or not contract.endswith(".spec.ts"):
                fail(f"#33 {component}: invalid contract path {contract!r}")
                continue
            path = (ROOT / contract).resolve()
            if path != folder / "contract.spec.ts" and not path.is_relative_to(ROOT / "tests/frontend_core/browser"):
                fail(f"#33 {component}: contract outside the browser suite {contract}")
                continue
            if path in visited:
                fail(f"#33 {component}: duplicate contract {contract}")
            visited.add(path)
            issue = contract_issue(path)
            if issue:
                fail(f"#33 {component}: {issue}")
        local = folder / "contract.spec.ts"
        if local.exists() and local not in visited:
            fail(f"#33 {component}: unregistered local contract")
        status = entry.get("status")
        if status != "production":
            if status == "backlog" and "deadline" not in entry:
                fail(f"#33 {component}: backlog entry requires deadline")
            continue
        pw_path = folder / "playwright.spec.py"
        if not pw_path.is_file():
            fail(f"#33 {component}: production requires playwright.spec.py")
            continue
        pw_text = pw_path.read_text(encoding="utf-8")
        if "@pytest.mark.skip" in pw_text and "backlog" in pw_text:
            fail(f"#33 {component}: production must not use backlog-skipped Playwright spec")
        if "focus=None" not in pw_text or "focus=root" not in pw_text or "full_page=False" not in pw_text:
            fail(f"#33 {component}: playwright.spec.py должен задать обзорный focus=None и рамку focus=root")

    if ERRORS:
        for err in ERRORS:
            print(f"check_ui_kit_docs: {err}", file=sys.stderr)
        return 1

    print(f"check_ui_kit_docs: OK ({len(catalog_by_name)} catalog entries, {len(registered)} registered)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
