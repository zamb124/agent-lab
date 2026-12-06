"""Окружение дочернего процесса: копия окружения родителя и точечные замены."""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path


def child_process_env(updates: Mapping[str, str] | None = None) -> dict[str, str]:
    """Копия окружения текущего процесса. ``updates`` перекрывают одноимённые ключи."""
    env = dict(os.environ)
    if updates is not None:
        env.update(dict(updates))
    return env


def sandbox_process_env(
    workspace_dir: Path,
    extra: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Минимальное окружение дочернего sandbox-процесса без секретов родительского пода."""
    parent_path = os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin")
    workspace = str(workspace_dir)
    env: dict[str, str] = {
        "PATH": parent_path,
        "HOME": workspace,
        "TMPDIR": workspace,
        "TMP": workspace,
        "TEMP": workspace,
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONNOUSERSITE": "1",
        "OMP_NUM_THREADS": "1",
        "OPENBLAS_NUM_THREADS": "1",
        "MKL_NUM_THREADS": "1",
        "NUMEXPR_NUM_THREADS": "1",
    }
    if extra is not None:
        env.update(dict(extra))
    return env


_RUNNER_COPIED_KEYS = (
    "SERVER__ENV",
    "SERVER__DEBUG",
    "SERVER__DEPLOYMENT_VERSION",
    "TRACING__OTLP_ENDPOINT",
    "TRACING__TEMPO_ENABLED",
    "NO_PROXY",
    "no_proxy",
    "TESTING",
    "PYTHONUNBUFFERED",
    "PYTHON_GIL",
    "GOROOT",
    "GOPATH",
    "GOCACHE",
    "DOTNET_ROOT",
    "DOTNET_CLI_HOME",
    "DOTNET_SKIP_FIRST_TIME_EXPERIENCE",
    "DOTNET_CLI_TELEMETRY_OPTOUT",
    "NUGET_PACKAGES",
    "UV_PYTHON_INSTALL_DIR",
)
_RUNNER_PRIVATE_KEY = "SANDBOX_EXEC__EXECUTION_TOKEN_PRIVATE_KEY"


def runner_workload_env(
    port: int,
    *,
    sandbox_url: str,
    execution_token_public_key: str,
) -> dict[str, str]:
    """Окружение exec runner: публичный ключ и трейс, без секретов пода.

    ``sandbox_url`` и ``execution_token_public_key`` резолвит супервизор из
    settings процесса: у exec-ребёнка нет секретов, чтобы вывести ключ самому.
    """
    if sandbox_url.strip() == "":
        raise ValueError("sandbox_url must be a non-empty string")
    if execution_token_public_key.strip() == "":
        raise ValueError("execution_token_public_key must be a non-empty string")
    extra: dict[str, str] = {
        "SERVER__PORT": str(port),
        "SERVER__SANDBOX_SERVICE_URL": sandbox_url,
        "TRACING__POSTGRES_ENABLED": "false",
        "GRANIAN_METRICS_ENABLED": "false",
    }
    for key, value in os.environ.items():
        if key == _RUNNER_PRIVATE_KEY:
            continue
        if key.startswith("SANDBOX_EXEC__") and value != "":
            extra[key] = value
    for key in _RUNNER_COPIED_KEYS:
        value = os.environ.get(key)
        if value is not None and value != "":
            extra[key] = value
    extra["SANDBOX_EXEC__EXECUTION_TOKEN_PUBLIC_KEY"] = execution_token_public_key
    return sandbox_process_env(Path("/tmp"), extra)


def trusted_workload_env(port: int) -> dict[str, str]:
    """Окружение capability и фермы: копия пода, свой порт, без своего порта метрик."""
    return child_process_env(
        {
            "SERVER__PORT": str(port),
            "GRANIAN_METRICS_ENABLED": "false",
        }
    )


def pod_name_env() -> str | None:
    """``HOSTNAME`` окружения процесса — имя пода в Kubernetes/test-стеке; None, если не задан."""
    return os.environ.get("HOSTNAME")


__all__ = [
    "child_process_env",
    "pod_name_env",
    "runner_workload_env",
    "sandbox_process_env",
    "trusted_workload_env",
]
