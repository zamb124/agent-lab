"""Проверки гейта scripts/gates/backend/cross_service_imports.py."""

from __future__ import annotations

from pathlib import Path

from scripts.gates.backend.cross_service_imports import (
    collect_core_app_imports,
    peer_import_allowed,
)


def _write(root: Path, relative: str, text: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    _ = path.write_text(text, encoding="utf-8")


def test_core_importing_apps_fails_and_docstring_does_not(tmp_path: Path) -> None:
    """Импорт apps.* из core — нарушение; упоминание в docstring — нет."""
    _write(tmp_path, "core/rag/provider.py", "from apps.rag.binding import Binding\n")
    _write(tmp_path, "core/clients/search_client.py", "import apps.search.models\n")
    _write(tmp_path, "core/app/factory.py", '"""Пример:\n    from apps.secrets.di import SecretsDi\n"""\n')
    errors = collect_core_app_imports(tmp_path)
    assert errors == [
        "core/clients/search_client.py -> apps.search.models",
        "core/rag/provider.py -> apps.rag.binding",
    ]


def test_peer_imports_only_models_task_names_and_library_domains() -> None:
    assert peer_import_allowed("apps.networkle.models.task")
    assert peer_import_allowed("apps.flows.src.models.flow_config")
    assert peer_import_allowed("apps.shop.tasks.task_names")
    assert peer_import_allowed("apps.worker_manifest")
    assert not peer_import_allowed("apps.networkle.db")
    assert not peer_import_allowed("apps.flows.src.db.bundle_seed_lock")
    assert not peer_import_allowed("apps.networkle.services.entity_service")
