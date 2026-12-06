"""Публичный контракт sandbox: один путь на все языки."""

from __future__ import annotations

from core.capabilities.models import RUNNER_EXECUTE_PATHS, RUNNER_VALIDATE_PATHS


def test_every_language_shares_one_exec_path() -> None:
    """Язык выбирается телом запроса, не адресом сервиса."""
    exec_services = {service for service, _path in RUNNER_EXECUTE_PATHS.values()}
    exec_paths = {path for _service, path in RUNNER_EXECUTE_PATHS.values()}
    validate_services = {service for service, _path in RUNNER_VALIDATE_PATHS.values()}
    validate_paths = {path for _service, path in RUNNER_VALIDATE_PATHS.values()}
    assert exec_services == {"sandbox"}
    assert exec_paths == {"/sandbox/api/v1/exec"}
    assert validate_services == {"sandbox"}
    assert validate_paths == {"/sandbox/api/v1/validate"}
    assert set(RUNNER_EXECUTE_PATHS) == {"python", "javascript", "typescript", "go", "csharp"}
