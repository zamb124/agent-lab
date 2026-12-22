#!/usr/bin/env python3
"""CI gate: builtin tool tags — whitelist, 1 tag (dual only networkle+worktracker)."""

from __future__ import annotations

import sys

from apps.flows.tools.builtin_catalog import builtin_tools

TOOL_TAG_WHITELIST: frozenset[str] = frozenset(
    {
        "networkle",
        "documents",
        "files",
        "sync",
        "worktracker",
        "wiki",
        "web",
        "knowledge",
        "scheduling",
        "google_docs",
        "google_sheets",
        "viz",
        "tables",
        "datasources",
        "flows",
        "flows_editor",
        "images",
        "text",
        "stock",
        "misc",
        "mail",
        "workspace",
    }
)

ALLOWED_DUAL: frozenset[str] = frozenset({"networkle", "worktracker"})


def _collect_errors() -> list[str]:
    errors: list[str] = []
    for tool_id, tool in builtin_tools().items():
        tags = list(tool.get_tags())
        if not (1 <= len(tags) <= 2):
            errors.append(
                f"{tool_id}: expected 1–2 tags, got {len(tags)} {tags!r}"
            )
            continue
        unknown = [tag for tag in tags if tag not in TOOL_TAG_WHITELIST]
        if unknown:
            errors.append(
                f"{tool_id}: unknown tags {unknown!r} (allowed={sorted(TOOL_TAG_WHITELIST)})"
            )
            continue
        if len(tags) == 2 and frozenset(tags) != ALLOWED_DUAL:
            errors.append(
                f"{tool_id}: dual tags must be {{networkle, worktracker}}, got {tags!r}"
            )
    return errors


def main() -> int:
    errors = _collect_errors()
    if errors:
        print(f"check_tool_tags: FAIL ({len(errors)} issue(s))", file=sys.stderr)
        for message in errors:
            print(f"  {message}", file=sys.stderr)
        return 1
    print(f"check_tool_tags: OK ({len(builtin_tools())} builtins)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
