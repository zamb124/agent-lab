#!/usr/bin/env python3
"""
CI-gate: сервисы не импортируют друг друга, `core/` не импортирует `apps/`.

Ребро `apps/<a> → apps/<b>` разрешено только для:
- `apps.<x>.tasks.task_names` из любого сервиса
  (declare_task + enqueue — единственный контракт постановки задачи);
- доменных моделей владельца (`apps.<svc>.models.*`, `apps.flows.src.models.*`) — канон
  межсервисного доступа к данным при доступной БД peer-домена (architecture.mdc);
- библиотечного домена без HTTP-процесса (`apps.worker_manifest`): его можно
  импортировать из хостов, сам он не импортирует ни один сервис.

Любое другое ребро `apps/<a> → apps/<b>` (services, config, db, api, runtime) — FAIL: общий код
уезжает в `core/`, владелец подключается через `core/clients`. Любой импорт `apps.*` из `core/` — FAIL.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

from scripts.gates.kit import REPO_ROOT

APPS_ROOT = REPO_ROOT / "apps"
SKIP_DIR_NAMES: frozenset[str] = frozenset({"vendor", "__pycache__", "desktop"})
LIBRARY_DOMAINS: frozenset[str] = frozenset({"worker_manifest"})


def _service_of(path: Path) -> str:
    return path.relative_to(APPS_ROOT).parts[0]


def imported_apps_modules(tree: ast.AST) -> list[str]:
    modules: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("apps."):
            modules.append(node.module)
        elif isinstance(node, ast.Import):
            modules.extend(alias.name for alias in node.names if alias.name.startswith("apps."))
    return modules


def _is_peer_model_module(module: str) -> bool:
    parts = module.split(".")
    layer_index = 3 if len(parts) > 3 and parts[2] == "src" else 2
    return len(parts) > layer_index and parts[layer_index] == "models"


def peer_import_allowed(module: str) -> bool:
    target_service = module.split(".")[1]
    if module.endswith(".tasks.task_names"):
        return True
    if target_service in LIBRARY_DOMAINS:
        return True
    return _is_peer_model_module(module)


def collect_edges() -> set[str]:
    edges: set[str] = set()
    for path in sorted(APPS_ROOT.rglob("*.py")):
        if SKIP_DIR_NAMES & set(path.parts):
            continue
        source_service = _service_of(path)
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for module in imported_apps_modules(tree):
            target_service = module.split(".")[1]
            if target_service == source_service or peer_import_allowed(module):
                continue
            edges.add(f"{path.relative_to(REPO_ROOT).as_posix()} -> {module}")
    return edges


def collect_core_app_imports(root: Path) -> list[str]:
    errors: list[str] = []
    for path in sorted((root / "core").rglob("*.py")):
        if SKIP_DIR_NAMES & set(path.parts):
            continue
        relative = path.relative_to(root).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        errors.extend(f"{relative} -> {module}" for module in imported_apps_modules(tree))
    return errors


def main() -> int:
    edges = sorted(collect_edges())
    core_errors = collect_core_app_imports(REPO_ROOT)
    if edges:
        print("check_cross_service_imports: FAIL — импорты между сервисами:")
        for edge in edges:
            print(f"  {edge}")
        print("Вынеси общий код в core/ или подключай владельца через core/clients (architecture.mdc).")
    if core_errors:
        print("check_cross_service_imports: FAIL — core/ импортирует apps/:")
        for error in core_errors:
            print(f"  {error}")
        print("Код, нужный core, живёт в core/ (main.mdc § Границы core и apps).")
    if edges or core_errors:
        return 1
    print("check_cross_service_imports: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
