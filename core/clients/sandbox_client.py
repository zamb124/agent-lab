"""HTTP client for the sandbox service on top of ServiceClient."""

from __future__ import annotations

from typing import NoReturn

from core.capabilities import (
    CapabilityCallRequest,
    CapabilityCallResponse,
    CapabilityDocumentation,
    CapabilityLanguage,
)
from core.clients.service_client import ServiceClient, ServiceClientError
from core.config.models import ServerConfig
from core.sandbox.guest.models import (
    GuestBuildBusyError,
    GuestEnsureLeaseRequest,
    GuestEnsureLeaseResponse,
    GuestLeaseCapError,
    GuestRebuildRequest,
    GuestRebuildResponse,
    SandboxGuestLogsResponse,
    SandboxGuestStatusResponse,
    SandboxGuestUnavailableError,
)
from core.types import require_json_object

_DOCUMENTATION_PATH = "/sandbox/api/v1/capabilities/documentation"
_CALL_PATH = "/sandbox/api/v1/capabilities/call"
_GUEST_API = "/sandbox/api/v1/guest"


def reraise_farm_error(exc: ServiceClientError) -> NoReturn:
    if exc.status_code is None:
        raise SandboxGuestUnavailableError(
            f"sandbox is unreachable: {exc}"
        ) from exc
    text = exc.response_text if exc.response_text is not None else str(exc)
    if exc.status_code == 409:
        if "cap" in text:
            raise GuestLeaseCapError(text) from exc
        raise GuestBuildBusyError(text) from exc
    if exc.status_code == 400:
        raise ValueError(text) from exc
    if exc.status_code == 404:
        raise LookupError(text) from exc
    raise exc


class SandboxClient:
    """REST client for sandbox capabilities and the guest farm."""

    def __init__(self, service_client: ServiceClient, server: ServerConfig) -> None:
        self._http: ServiceClient = service_client
        self._server: ServerConfig = server

    async def get_documentation(self, language: CapabilityLanguage) -> CapabilityDocumentation:
        raw = await self._http.get(
            "sandbox",
            _DOCUMENTATION_PATH,
            params={"language": language},
            timeout=30.0,
        )
        if not isinstance(raw, dict):
            raise RuntimeError("capability documentation response must be an object")
        return CapabilityDocumentation.model_validate(raw)

    async def call(
        self,
        request: CapabilityCallRequest,
        *,
        timeout: float,
    ) -> CapabilityCallResponse:
        """POST /capabilities/call; status != ok — RuntimeError."""
        if timeout <= 0:
            raise ValueError("timeout must be positive")
        raw = await self._http.post(
            "sandbox",
            _CALL_PATH,
            json=require_json_object(
                request.model_dump(mode="json"),
                "CapabilityCallRequest",
            ),
            timeout=timeout,
        )
        response = CapabilityCallResponse.model_validate(raw)
        if response.status != "ok":
            raise RuntimeError(
                f"capability call {request.name!r} status={response.status!r}"
            )
        return response

    def a2a_url(self, flow_id: str, node_id: str) -> str:
        base = self._server.get_service_url("sandbox").rstrip("/")
        return f"{base}{_GUEST_API}/a2a/{flow_id}/{node_id}"

    async def rebuild(self, body: GuestRebuildRequest) -> GuestRebuildResponse:
        try:
            raw = await self._http.post(
                "sandbox",
                f"{_GUEST_API}/rebuild",
                json=body.model_dump(mode="json"),
                timeout=600.0,
            )
        except ServiceClientError as exc:
            reraise_farm_error(exc)
        return GuestRebuildResponse.model_validate(require_json_object(raw, "guest.rebuild"))

    async def ensure_lease(self, body: GuestEnsureLeaseRequest) -> GuestEnsureLeaseResponse:
        try:
            raw = await self._http.post(
                "sandbox",
                f"{_GUEST_API}/leases/ensure",
                json=body.model_dump(mode="json"),
                timeout=600.0,
            )
        except ServiceClientError as exc:
            reraise_farm_error(exc)
        return GuestEnsureLeaseResponse.model_validate(
            require_json_object(raw, "guest.ensure_lease")
        )

    async def status(self, flow_id: str, node_id: str) -> SandboxGuestStatusResponse:
        try:
            raw = await self._http.get(
                "sandbox",
                f"{_GUEST_API}/runtimes/{flow_id}/{node_id}",
                timeout=30.0,
            )
        except ServiceClientError as exc:
            reraise_farm_error(exc)
        return SandboxGuestStatusResponse.model_validate(
            require_json_object(raw, "guest.status")
        )

    async def logs(
        self,
        flow_id: str,
        node_id: str,
        *,
        task_id: str | None = None,
        session_id: str | None = None,
        context_id: str | None = None,
    ) -> SandboxGuestLogsResponse:
        params: dict[str, str] = {}
        if task_id is not None:
            if task_id.strip() == "":
                raise ValueError("task_id must be non-empty when provided")
            params["task_id"] = task_id
        if session_id is not None:
            if session_id.strip() == "":
                raise ValueError("session_id must be non-empty when provided")
            params["session_id"] = session_id
        if context_id is not None:
            if context_id.strip() == "":
                raise ValueError("context_id must be non-empty when provided")
            params["context_id"] = context_id
        try:
            raw = await self._http.get(
                "sandbox",
                f"{_GUEST_API}/runtimes/{flow_id}/{node_id}/logs",
                timeout=30.0,
                params=params if params else None,
            )
        except ServiceClientError as exc:
            reraise_farm_error(exc)
        return SandboxGuestLogsResponse.model_validate(
            require_json_object(raw, "guest.logs")
        )

    async def drop(self, flow_id: str, node_id: str) -> None:
        try:
            _ = await self._http.delete(
                "sandbox",
                f"{_GUEST_API}/runtimes/{flow_id}/{node_id}",
                timeout=60.0,
            )
        except ServiceClientError as exc:
            reraise_farm_error(exc)
