"""Публичные URL Files API: каждый сервис самодостаточен, без frontend-канона."""

from __future__ import annotations

from contextvars import ContextVar

from core.ai import PROVIDER_INFERENCE

# HTTP public path segment (ingress) для service_name процесса.
_PUBLIC_SEGMENTS = {"office": "documents"}
_SERVICE_BY_SEGMENT = {segment: name for name, segment in _PUBLIC_SEGMENTS.items()}
_SERVICE_TO_FILES_ROUTE_SEGMENT: dict[str, str] = {
    **_PUBLIC_SEGMENTS,
    "flows_worker": "flows",
    "networkle_worker": "networkle",
    "networkle_summary_worker": "networkle",
    "rag_worker": "rag",
    "sync_worker": "sync",
    "search_worker": "search",
    "idle_worker": "frontend",
}

_files_route_segment: ContextVar[str | None] = ContextVar(
    "files_route_segment",
    default=None,
)


def normalize_files_route_segment(service_or_segment: str) -> str:
    raw = service_or_segment.strip().strip("/")
    if raw == "":
        raise ValueError("files route segment is required")
    mapped = _SERVICE_TO_FILES_ROUTE_SEGMENT.get(raw)
    if mapped is not None:
        return mapped
    return raw


def resolve_files_route_segment(
    service_name: str,
    *,
    documentation_gateway_prefix: str | None = None,
) -> str:
    if documentation_gateway_prefix is not None and documentation_gateway_prefix.strip() != "":
        return normalize_files_route_segment(documentation_gateway_prefix)
    return normalize_files_route_segment(service_name)


def set_files_route_segment(route_segment: str) -> None:
    _ = _files_route_segment.set(normalize_files_route_segment(route_segment))


def get_files_route_segment() -> str | None:
    value = _files_route_segment.get()
    if value is None:
        return None
    if value.strip() == "":
        raise RuntimeError("files route segment ContextVar is empty")
    return value


def require_files_route_segment() -> str:
    value = get_files_route_segment()
    if value is None:
        raise RuntimeError(
            "files route segment is not configured; call set_files_route_segment "
            + "from create_service_app / worker bootstrap"
        )
    return value


def files_api_target(route_segment: str | None = None) -> tuple[str, str]:
    """Возвращает имя сервиса для HTTP-клиента и публичный префикс его Files API."""
    segment = (
        normalize_files_route_segment(route_segment)
        if route_segment is not None
        else require_files_route_segment()
    )
    if segment in {"router", PROVIDER_INFERENCE}:
        raise ValueError(f"{segment} does not expose the Files API")
    return _SERVICE_BY_SEGMENT.get(segment, segment), f"/{segment}/api/v1/files"


def files_api_prefix(route_segment: str | None = None) -> str:
    return files_api_target(route_segment)[1]


def files_download_url(file_id: str, *, route_segment: str | None = None) -> str:
    if file_id.strip() == "":
        raise ValueError("file_id is required")
    return f"{files_api_prefix(route_segment)}/download/{file_id}"


__all__ = [
    "files_api_prefix",
    "files_api_target",
    "files_download_url",
    "get_files_route_segment",
    "normalize_files_route_segment",
    "require_files_route_segment",
    "resolve_files_route_segment",
    "set_files_route_segment",
]
