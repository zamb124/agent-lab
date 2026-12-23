#!/usr/bin/env python3
"""CI: проверяет, что TtsTextPipeline.transform вызывается ровно из одного места.

Единственное легальное место вызова — ``PronunciationAwareTTSClient`` в
``core/clients/tts_client.py``. Любой прямой импорт ``TtsTextPipeline`` или
``get_tts_text_pipeline`` в ``apps/**`` запрещён.

Выход: 0 — ОК, 1 — нарушение.
"""
from __future__ import annotations

import sys

from scripts.gates.kit import REPO_ROOT as ROOT

# Dry-run REST endpoint is the only consumer under apps/.
_DRY_RUN = "apps/voice/api/company_pronunciation_rules.py"

_FORBIDDEN_PATTERNS = [
    "TtsTextPipeline",
    "get_tts_text_pipeline",
]


def main() -> int:
    violations: list[str] = []

    for py_file in (ROOT / "apps").rglob("*.py"):
        if not py_file.is_file():
            continue
        rel = py_file.relative_to(ROOT).as_posix()
        if rel == _DRY_RUN:
            continue
        try:
            content = py_file.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for pattern in _FORBIDDEN_PATTERNS:
            if pattern in content:
                violations.append(f"  {rel}: запрещённый импорт/использование {pattern!r}")

    if violations:
        print("check_tts_pipeline_single_apply: FAILED", file=sys.stderr)
        print("TtsTextPipeline должен вызываться только из PronunciationAwareTTSClient.", file=sys.stderr)
        print("Нарушения:", file=sys.stderr)
        for v in violations:
            print(v, file=sys.stderr)
        return 1

    print("check_tts_pipeline_single_apply: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
