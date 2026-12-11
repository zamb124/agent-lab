#!/usr/bin/env python3
"""Канон Flow UI поверх чистого A2A 1.0.

Проверки:

1. Capability ``ui.*`` в capability-gateway — только ``ui.render`` и ``ui.navigate``.
2. В зонах Flow UI нет маркеров недоделанности и слоёв совместимости
   (``TODO|FIXME|HACK|XXX|compat|legacy|deprecated|shim|_v2|V2``).
3. Ключи рендереров ``blocks/*.ts`` совпадают с типами Pydantic-union ``FlowUIBlock``;
   ``STATE_PATH_PATTERN`` и ``INPUT_BLOCK_TYPES`` в ``protocol/constants.ts`` равны
   значениям ``core/ui_document/document.py``.
4. Бюджеты строк ``MAX_FILE_LINES``, ``MAX_FLOW_UI_LINES``, ``MAX_EDITOR_LINES`` для ``flow-ui/``
   и редактора интерфейса (``interface-editor/`` + модалки ``flows-interface-*``).
5. Sandbox блока ``html``: в ``flow-ui/`` нет ``allow-same-origin``/``unsafe-eval``; константы
   CSP/sandbox ``html-sandbox.ts`` совпадают с фикстурой ``tests/fixtures/flow_ui/html_sandbox.json``.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import get_args

from core.ui_document.document import INPUT_BLOCK_TYPES, STATE_PATH_PATTERN, FlowUIBlock
from scripts.gates.kit import REPO_ROOT as ROOT

FLOW_UI_LIB = ROOT / "core/frontend/static/lib/flow-ui"
EDITOR_DIR = ROOT / "apps/flows/ui/components/interface-editor"
EDITOR_MODALS = sorted((ROOT / "apps/flows/ui/modals").glob("flows-interface-*.ts"))
SANDBOX_FIXTURE = ROOT / "tests/fixtures/flow_ui/html_sandbox.json"

MAX_FILE_LINES = 720
# Потолок зоны — перебазирован 10000 → 12000: зона выросла легитимными фичами
# (embed-shell, редактор интерфейсов, voice, memory) при соблюдённом per-file
# лимите 720. Per-file бюджет — давление декомпозиции, общий — сигнал разрастания;
# при следующем упоре искать экстракцию подсистемы, а не повышать снова.
MAX_FLOW_UI_LINES = 12000
MAX_EDITOR_LINES = 2900

UNFINISHED_MARKERS = re.compile(
    r"\b(?:TODO|FIXME|HACK|XXX|compat|legacy|deprecated)\b|(?<!lit-)\bshim\b|_v2\b|\bV2\b"
)

def _rel(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def _line_count(path: Path) -> int:
    return len(path.read_text(encoding="utf-8").splitlines())


def _flow_ui_zone_files() -> list[Path]:
    zone: list[Path] = sorted(FLOW_UI_LIB.rglob("*.ts"))
    zone.extend(sorted(EDITOR_DIR.glob("*.ts")))
    zone.extend(EDITOR_MODALS)
    zone.extend(sorted((ROOT / "core/ui_document").glob("*.py")))
    zone.extend(sorted((ROOT / "apps/flows/src/api/v1").glob("flow_ui*.py")))
    zone.extend(sorted((ROOT / "apps/flows/src/services").glob("flow_ui*.py")))
    return zone


UI_CAPABILITY_KEY = re.compile(r"""["']ui\.([a-z_]+)["']\s*:""")
ALLOWED_UI_CAPABILITIES = frozenset({"render", "navigate"})


def _check_ui_capabilities(failures: list[str]) -> None:
    for path in sorted((ROOT / "apps/sandbox/capability").rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        for match in UI_CAPABILITY_KEY.finditer(path.read_text(encoding="utf-8")):
            if match.group(1) not in ALLOWED_UI_CAPABILITIES:
                failures.append(f"{_rel(path)}: capability ui.{match.group(1)} — допустимы только ui.render и ui.navigate")


def _check_unfinished_markers(failures: list[str]) -> None:
    for path in _flow_ui_zone_files():
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            match = UNFINISHED_MARKERS.search(line)
            if match is not None:
                failures.append(f"{_rel(path)}:{number}: unfinished/compat marker {match.group(0)!r}")


def _python_block_types() -> set[str]:
    union = get_args(FlowUIBlock)[0]
    return {str(model.model_fields["type"].default) for model in get_args(union)}


def _js_renderer_keys() -> set[str]:
    """Методы объектов ``export const *_BLOCKS = { ... }`` — по одному рендереру на тип блока."""
    table_start = re.compile(r"^export const [A-Z_]+_BLOCKS(?:: [^=]+)? = Object\.freeze\(\{$")
    method = re.compile(r"^    ([a-z_]+)\([^)]*\)(?::\s*[^ {][^{]*)? \{$")
    keys: set[str] = set()
    for path in sorted((FLOW_UI_LIB / "blocks").glob("*.ts")):
        if path.name == "registry.ts":
            continue
        inside_table = False
        for line in path.read_text(encoding="utf-8").splitlines():
            if table_start.match(line):
                inside_table = True
                continue
            if inside_table and line == "});":
                inside_table = False
                continue
            if inside_table:
                found = method.match(line)
                if found:
                    keys.add(found.group(1))
    return keys


def _check_registry_parity(failures: list[str]) -> None:
    python_types = _python_block_types()
    js_keys = _js_renderer_keys()
    for missing in sorted(python_types - js_keys):
        failures.append(f"flow-ui blocks: no renderer for grammar type {missing!r}")
    for extra in sorted(js_keys - python_types):
        failures.append(f"flow-ui blocks: renderer {extra!r} has no grammar type")


def _check_grammar_constants(failures: list[str]) -> None:
    constants_path = FLOW_UI_LIB.parent / "a2a" / "constants.ts"
    source = constants_path.read_text(encoding="utf-8")
    pattern = re.search(r"^export const STATE_PATH_PATTERN = /(.+)/;$", source, re.MULTILINE)
    if pattern is None or pattern.group(1) != STATE_PATH_PATTERN:
        failures.append(f"{_rel(constants_path)}: STATE_PATH_PATTERN differs from core/ui_document/document.py")
    types_block = re.search(
        r"^export const INPUT_BLOCK_TYPES(?:: [^=]+)? = (?:Object\.freeze\()?new Set(?:<string>)?\(\[\n((?:    '[a-z_]+',\n)+)\]\)(?:\)\))?;$",
        source,
        re.MULTILINE,
    )
    if types_block is None:
        failures.append(f"{_rel(constants_path)}: INPUT_BLOCK_TYPES set literal not found")
        return
    js_types = set(re.findall(r"'([a-z_]+)'", types_block.group(1)))
    if js_types != set(INPUT_BLOCK_TYPES):
        failures.append(f"{_rel(constants_path)}: INPUT_BLOCK_TYPES differs from core/ui_document/document.py")


def _check_budgets(failures: list[str]) -> None:
    flow_ui_files = sorted(FLOW_UI_LIB.rglob("*.ts"))
    editor_files = sorted(EDITOR_DIR.glob("*.ts")) + EDITOR_MODALS
    for path in flow_ui_files + editor_files:
        lines = _line_count(path)
        if lines > MAX_FILE_LINES:
            failures.append(f"{_rel(path)}: {lines} lines > {MAX_FILE_LINES}")
    flow_ui_total = sum(_line_count(path) for path in flow_ui_files)
    if flow_ui_total > MAX_FLOW_UI_LINES:
        failures.append(f"flow-ui sources: {flow_ui_total} lines > {MAX_FLOW_UI_LINES}")
    editor_total = sum(_line_count(path) for path in editor_files)
    if editor_total > MAX_EDITOR_LINES:
        failures.append(f"interface editor: {editor_total} lines > {MAX_EDITOR_LINES}")


def _check_sandbox(failures: list[str]) -> None:
    forbidden = re.compile(r"allow-same-origin|unsafe-eval")
    for path in sorted(FLOW_UI_LIB.rglob("*.ts")):
        text = path.read_text(encoding="utf-8")
        for number, line in enumerate(text.splitlines(), start=1):
            if forbidden.search(line):
                failures.append(f"{_rel(path)}:{number}: sandbox escape {forbidden.search(line).group(0)!r}")
    sandbox_source = (FLOW_UI_LIB / "runtime/html-sandbox.ts").read_text(encoding="utf-8")
    csp = re.search(r'^export const FLOW_UI_HTML_CSP = "([^"]+)";$', sandbox_source, re.MULTILINE)
    sandbox = re.search(r"^export const FLOW_UI_HTML_SANDBOX = '([^']+)';$", sandbox_source, re.MULTILINE)
    if csp is None or sandbox is None:
        failures.append("html-sandbox.ts: FLOW_UI_HTML_CSP / FLOW_UI_HTML_SANDBOX constants not found")
        return
    fixture = json.loads(SANDBOX_FIXTURE.read_text(encoding="utf-8"))
    if fixture["csp"] != csp.group(1):
        failures.append(f"html-sandbox.ts: CSP differs from {_rel(SANDBOX_FIXTURE)}")
    if fixture["sandbox"] != sandbox.group(1):
        failures.append(f"html-sandbox.ts: sandbox differs from {_rel(SANDBOX_FIXTURE)}")


def main() -> int:
    failures: list[str] = []
    _check_ui_capabilities(failures)
    _check_unfinished_markers(failures)
    _check_registry_parity(failures)
    _check_grammar_constants(failures)
    _check_budgets(failures)
    _check_sandbox(failures)

    if failures:
        print("Flow UI hard-cut gate failed:", file=sys.stderr)
        for item in failures:
            print(f"  - {item}", file=sys.stderr)
        return 1
    print("flow_ui_canon: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
