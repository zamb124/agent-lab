#!/usr/bin/env python3
"""CI gate: every authz tuple helper appears in matching backfill or FGA-only allowlist."""

from __future__ import annotations

import ast
import sys
from pathlib import Path

from scripts.gates.kit import REPO_ROOT as _ROOT

# Helpers that have no SQL recovery source — OpenFGA store backup is SoT.
# Also non-tuple validators/helpers that live next to tuples.
_FGA_ONLY_NO_SQL_SOURCE: frozenset[str] = frozenset(
    {
        "assert_viewer_or_editor",
        # Wiki page members (viewer/editor)
        "wiki_page_member_tuple",
        # NETWORKLE grants beyond structural owner/namespace
        "networkle_grant_tuple",
        # Mail managers/members beyond owner+company
        "mailbox_binding_member_tuple",
        "mailbox_binding_manager_tuple",
        # Document members / company_visible / source (structural owner is SQL)
        "document_catalog_member_tuple",
        "document_catalog_company_viewer_tuple",
        "document_catalog_source_tuple",
        "document_file_member_tuple",
        "document_file_source_tuple",
        # Worktracker queue members
        "work_queue_member_tuple",
        # Flows owners may be system users and are not persisted in config.
        "flow_owner_tuple",
        # Stock warehouse owner/members are FGA grants (нет owner-колонки в SQL)
        "stock_warehouse_owner_tuple",
        "stock_warehouse_member_tuple",
    }
)


def _tuple_modules() -> list[Path]:
    paths: list[Path] = []
    for pattern in ("apps/*/authz/tuples.py", "core/*/authz/tuples.py"):
        paths.extend(_ROOT.glob(pattern))
    return sorted({p.resolve() for p in paths if p.is_file()})


_EXTRA_BACKFILL: dict[str, str] = {
    "core/documents/authz/tuples.py": "apps/office/authz/backfill.py",
}


def _backfill_text_for(tuples_path: Path) -> str:
    parts: list[str] = []
    sibling = tuples_path.with_name("backfill.py")
    if sibling.is_file():
        parts.append(sibling.read_text(encoding="utf-8"))
    extra = _EXTRA_BACKFILL.get(tuples_path.relative_to(_ROOT).as_posix())
    if extra is not None:
        extra_path = _ROOT / extra
        parts.append(extra_path.read_text(encoding="utf-8"))
    return "\n".join(parts)


def _called_names(tree: ast.AST) -> set[str]:
    calls: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                calls.add(node.func.id)
            elif isinstance(node.func, ast.Attribute):
                calls.add(node.func.attr)
    return calls


def missing_tuple_helpers(source: str, backfill: str) -> list[str]:
    """Follow local builders from actual calls. Imports and comments do not produce tuples."""
    builders = {
        node.name: node
        for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef)
    }
    pending = _called_names(ast.parse(backfill)) & builders.keys()
    covered: set[str] = set()
    while pending:
        name = pending.pop()
        covered.add(name)
        pending.update((_called_names(builders[name]) & builders.keys()) - covered)
    return sorted(
        name for name in builders.keys() - covered - _FGA_ONLY_NO_SQL_SOURCE
        if not name.startswith("_")
    )


def main() -> int:
    errors: list[str] = []
    for path in _tuple_modules():
        text = path.read_text(encoding="utf-8")
        backfill = _backfill_text_for(path)
        rel = path.relative_to(_ROOT).as_posix()
        for helper in missing_tuple_helpers(text, backfill):
            errors.append(f"{rel}: tuple helper `{helper}` missing from matching backfill")

    if errors:
        print("check_authz_backfill_completeness FAILED:", file=sys.stderr)
        for item in errors:
            print(f"  - {item}", file=sys.stderr)
        return 1
    print("check_authz_backfill_completeness OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
