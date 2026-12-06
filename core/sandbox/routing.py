"""Внутренний маршрут супервизора: язык запроса → дочерний процесс на loopback."""

from __future__ import annotations

_WORKLOAD_BY_LANGUAGE: dict[str, str] = {
    "python": "python",
    "javascript": "node",
    "typescript": "node",
    "go": "go",
    "csharp": "csharp",
}

_EXEC_PATH = "/exec/api/v1/execute"
_VALIDATE_PATH = "/exec/api/v1/validate"
_ANALYZE_PATH = "/exec/api/v1/analyze"
_LSP_PREFIX = "/exec/api/v1/lsp"


def workload_name_for_language(language: str) -> str:
    name = _WORKLOAD_BY_LANGUAGE.get(language)
    if name is None:
        raise ValueError(f"unsupported sandbox language: {language}")
    return name


def exec_path(language: str) -> str:
    _ = workload_name_for_language(language)
    return _EXEC_PATH


def validate_path(language: str) -> str:
    _ = workload_name_for_language(language)
    return _VALIDATE_PATH


def analyze_path(language: str) -> str:
    _ = workload_name_for_language(language)
    return _ANALYZE_PATH


def lsp_prefix(language: str) -> str:
    _ = workload_name_for_language(language)
    return _LSP_PREFIX
