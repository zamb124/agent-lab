#!/usr/bin/env python3
"""Создавать STT, TTS и VAD можно только через `core.ai.runtime`.

Фабрики вызывает `voice_resolver`. DI устанавливает конфигурацию, каталог
читает её. Остальные потребители импортируют только контракты и ошибки.
"""

from __future__ import annotations

import ast
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import override

from scripts.gates.kit import REPO_ROOT

APPS_ROOT = REPO_ROOT / "apps"
CORE_ROOT = REPO_ROOT / "core"

_CONTRACTS = {
    "core.clients.stt_client": {"BaseSTTClient", "STTTranscriptionResult", "AudioTranscriptionStatus"},
    "core.clients.tts_client": {"BaseTTSClient", "TTSResult", "TTSInferenceHttpError"},
    "core.clients.vad_client": {"BaseVADClient", "VADSegment"},
}
_RESOLVER = "core.clients.voice_resolver"
_RESOLVER_IMPORTS = {
    "core/di/platform_voice.py": {"VoiceResolver", "install_voice_resolver", "reset_voice_resolver"},
    "core/ai/company_settings/platform_defaults.py": {"require_voice_resolver"},
}
_WATCHED = {*_CONTRACTS, _RESOLVER}


@dataclass(frozen=True, slots=True)
class Violation:
    path: Path
    lineno: int
    name: str
    module: str

    @override
    def __str__(self) -> str:
        rel = self.path.relative_to(REPO_ROOT)
        return (
            f"{rel}:{self.lineno}: forbidden direct import "
            f"`{self.name}` from `{self.module}` — use "
            f"`core.ai.runtime`"
        )


def _iter_python_files(root: Path) -> Iterable[Path]:
    for path in root.rglob("*.py"):
        rel = path.relative_to(REPO_ROOT)
        parts = set(rel.parts)
        if "__pycache__" in parts or "node_modules" in parts:
            continue
        yield path


def check_voice_imports(path: Path, source: str) -> list[Violation]:
    rel = path.relative_to(REPO_ROOT).as_posix()
    if not any(name.rsplit(".", 1)[-1] in source for name in _WATCHED):
        return []
    violations: list[Violation] = []
    for node in ast.walk(ast.parse(source, filename=str(path))):
        if not isinstance(node, (ast.Import, ast.ImportFrom)):
            continue
        for alias in node.names:
            if isinstance(node, ast.Import):
                module = alias.name
            else:
                module = node.module or ""
                if node.level == 1 and path.parent == CORE_ROOT / "clients":
                    module = f"core.clients.{module}" if module else "core.clients"
                if module == "core.clients":
                    module = f"{module}.{alias.name}"
            if module not in _WATCHED:
                continue
            if module == _RESOLVER:
                if rel == "core/ai/runtime.py" or alias.name in _RESOLVER_IMPORTS.get(rel, set()):
                    continue
            elif rel == "core/clients/voice_resolver.py" or alias.name in _CONTRACTS[module]:
                continue
            violations.append(Violation(path=path, lineno=node.lineno, name=alias.name, module=module))
    return violations


def main() -> int:
    roots_ok = True
    if not APPS_ROOT.is_dir():
        print(f"check_voice_resolver_usage: apps directory not found at {APPS_ROOT}")
        roots_ok = False
    if not CORE_ROOT.is_dir():
        print(f"check_voice_resolver_usage: core directory not found at {CORE_ROOT}")
        roots_ok = False
    if not roots_ok:
        return 1

    all_violations: list[Violation] = []

    for root in (APPS_ROOT, CORE_ROOT):
        for path in _iter_python_files(root):
            all_violations.extend(check_voice_imports(path, path.read_text(encoding="utf-8")))

    if not all_violations:
        print("check_voice_resolver_usage: OK")
        return 0

    print("check_voice_resolver_usage: FAIL", file=sys.stderr)
    for v in all_violations:
        print(str(v), file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
