#!/usr/bin/env python3
"""CI gate: product code uses FileReader.read(ReadFileArgs), not bypass extract pipeline."""

from __future__ import annotations

import ast
import sys

from scripts.gates.kit import REPO_ROOT as ROOT

SCAN_ROOTS = (ROOT / "apps", ROOT / "core")
READER = ROOT / "core/files/reader"
# Native editing preserves layout, formulae and styles. Only these writers and
# typed table adapters may use native SDKs outside the document decoder.
NATIVE = {
    "apps/office/services/document_mutations.py": {"docx", "openpyxl"},
    "core/data_tables/export_tabular.py": {"openpyxl"},
    "core/data_tables/import_tabular.py": {"openpyxl"},
    "core/files/writer/service.py": {"docx", "openpyxl", "pymupdf"},
    "core/files/docx_template/engine.py": {"docxtpl"},
}
DOCUMENT_SDK = frozenset({
    "pypdf", "PyPDF2", "fitz", "pymupdf", "pdfplumber", "pdfminer", "pdf2image",
    "pypdfium2", "markitdown", "unstructured", "docx", "docxtpl", "pptx", "xlrd",
    "openpyxl", "odf", "striprtf",
})
INTERNAL = frozenset({"_get_or_extract", "build_file_extract", "read_raw", "read_raw_bytes", "FileDecoder"})
RETIRED = frozenset({"documents_read", "documents.read"})


def violations_in(source: str, relative: str) -> list[str]:
    if not any(token in source for token in DOCUMENT_SDK | INTERNAL | RETIRED):
        return []
    issues: list[str] = []
    for node in ast.walk(ast.parse(source, filename=relative)):
        names: list[str] = []
        if isinstance(node, ast.Import):
            names = [entry.name for entry in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or ""]
            for entry in node.names:
                if entry.name in INTERNAL:
                    issues.append(f"{relative}:{node.lineno}: internal reader import {entry.name}")
        elif isinstance(node, ast.Call):
            func = node.func
            called = func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else ""
            if called in INTERNAL:
                issues.append(f"{relative}:{node.lineno}: {called} bypasses FileReader.read")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in RETIRED:
            issues.append(f"{relative}:{node.lineno}: use read_file with refs or files.read")
        if not isinstance(node, (ast.Import, ast.ImportFrom)):
            continue
        for name in names:
            sdk = name.partition(".")[0]
            if sdk in DOCUMENT_SDK and sdk not in NATIVE.get(relative, set()):
                issues.append(f"{relative}:{node.lineno}: use FileReader/FileWriter instead of {sdk}")
    return issues


def main() -> int:
    violations: list[str] = []
    for root in SCAN_ROOTS:
        for path in root.rglob("*.py"):
            if path.is_relative_to(READER) or not path.is_file():
                continue
            violations.extend(violations_in(path.read_text(encoding="utf-8"), path.relative_to(ROOT).as_posix()))

    if violations:
        print("FileReader canon violations:", file=sys.stderr)
        for item in violations:
            print(f"  - {item}", file=sys.stderr)
        return 1

    print("FileReader canon: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
