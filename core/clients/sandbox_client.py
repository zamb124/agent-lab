"""HTTP client for the sandbox service on top of ServiceClient."""

from __future__ import annotations

from typing import NoReturn
from uuid import UUID

from fastapi import WebSocket

from core.capabilities import (
    CapabilityCallRequest,
    CapabilityCallResponse,
    CapabilityDocumentation,
    CapabilityLanguage,
    CapabilityManifest,
    CodeExecutionRequest,
    CodeExecutionResponse,
    CodeLspSession,
    CodeLspSessionCreateRequest,
    CodeValidationRequest,
    CodeValidationResponse,
)
from core.capabilities.models import (
    SANDBOX_CAPABILITIES_PREFIX,
    SANDBOX_CAPABILITY_CALL_PATH,
    SANDBOX_EXEC_PATH,
    SANDBOX_GUEST_PREFIX,
    SANDBOX_LSP_PREFIX,
    SANDBOX_VALIDATE_PATH,
)
from core.clients.service_client import ServiceClient, ServiceClientError
from core.clients.service_websocket import proxy_service_websocket
from core.config.models import ServerConfig
from core.errors.boundary import PlatformConflictError
from core.sandbox.guest.models import (
    GuestBuildBusyError,
    GuestEnsureLeaseRequest,
    GuestEnsureLeaseResponse,
    GuestLease,
    GuestLeaseCapError,
    GuestLeaseConflictError,
    GuestRebuildRequest,
    GuestRebuildResponse,
    SandboxGuestLogsResponse,
    SandboxGuestStatusResponse,
    SandboxGuestUnavailableError,
)
from core.types import parse_json_object, require_json_object


def reraise_farm_error(exc: ServiceClientError) -> NoReturn:
    if exc.status_code is None:
        raise SandboxGuestUnavailableError(
            f"sandbox is unreachable: {exc}"
        ) from exc
    text = exc.response_text if exc.response_text is not None else str(exc)
    if exc.status_code == 409:
        conflict = parse_json_object(text, "sandbox conflict")
        detail, code = conflict.get("detail"), conflict.get("error_code")
        if not isinstance(detail, str) or not detail or not isinstance(code, str) or not code:
            raise exc
        if code == "guest_lease_cap_exceeded":
            raise GuestLeaseCapError(detail) from exc
        if code == "guest_build_busy":
            raise GuestBuildBusyError(detail) from exc
        if code == "guest_lease_conflict":
            raise GuestLeaseConflictError(detail) from exc
        raise PlatformConflictError(detail, error_code=code) from exc
    if exc.status_code == 400:
        raise ValueError(text) from exc
    if exc.status_code == 404:
        raise LookupError(text) from exc
    raise exc


class SandboxClient:
    """Typed client for sandbox execution, validation, capabilities and guest programs."""

    def __init__(self, service_client: ServiceClient, server: ServerConfig) -> None:
        self._http: ServiceClient = service_client
        self._server: ServerConfig = server

    async def execute(
        self, request: CodeExecutionRequest, *, timeout: float
    ) -> CodeExecutionResponse:
        raw = await self._http.post(
            "sandbox",
            SANDBOX_EXEC_PATH,
            json=request.model_dump(mode="json", exclude_none=True),
            timeout=timeout,
        )
        return CodeExecutionResponse.model_validate(raw)

    async def validate(
        self, request: CodeValidationRequest, *, timeout: float
    ) -> CodeValidationResponse:
        raw = await self._http.post(
            "sandbox",
            SANDBOX_VALIDATE_PATH,
            json=request.model_dump(mode="json", exclude_none=True),
            timeout=timeout,
        )
        return CodeValidationResponse.model_validate(raw)

    async def create_lsp_session(self, request: CodeLspSessionCreateRequest) -> CodeLspSession:
        raw = await self._http.post(
            "sandbox",
            f"{SANDBOX_LSP_PREFIX}/session",
            json=request.model_dump(mode="json"),
            timeout=60.0,
        )
        return CodeLspSession.model_validate(raw)

    async def connect_lsp(
        self, websocket: WebSocket, language: CapabilityLanguage, session_id: UUID
    ) -> None:
        prefix = f"{SANDBOX_LSP_PREFIX}/{language}"
        try:
            _ = await self._http.get("sandbox", f"{prefix}/session/{session_id}", timeout=10.0)
        except ServiceClientError as exc:
            await websocket.accept()
            if exc.status_code == 404:
                await websocket.close(code=1008)
                return
            await websocket.close(code=1011)
            raise
        await proxy_service_websocket(websocket, "sandbox", f"{prefix}/ws/{session_id}")

    async def manifest(self, *, timeout: float) -> CapabilityManifest:
        raw = await self._http.get(
            "sandbox", f"{SANDBOX_CAPABILITIES_PREFIX}/manifest", timeout=timeout
        )
        return CapabilityManifest.model_validate(raw)

    async def get_documentation(self, language: CapabilityLanguage) -> CapabilityDocumentation:
        raw = await self._http.get(
            "sandbox",
            f"{SANDBOX_CAPABILITIES_PREFIX}/documentation",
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
            SANDBOX_CAPABILITY_CALL_PATH,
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

    def a2a_url(self, lease: GuestLease) -> str:
        base = self._server.get_service_url("sandbox").rstrip("/")
        return f"{base}{lease.a2a_path()}"

    async def rebuild(self, body: GuestRebuildRequest) -> GuestRebuildResponse:
        try:
            raw = await self._http.post(
                "sandbox",
                f"{SANDBOX_GUEST_PREFIX}/rebuild",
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
                f"{SANDBOX_GUEST_PREFIX}/leases/ensure",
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
                f"{SANDBOX_GUEST_PREFIX}/runtimes/{flow_id}/{node_id}",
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
                f"{SANDBOX_GUEST_PREFIX}/runtimes/{flow_id}/{node_id}/logs",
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
                f"{SANDBOX_GUEST_PREFIX}/runtimes/{flow_id}/{node_id}",
                timeout=60.0,
            )
        except ServiceClientError as exc:
            reraise_farm_error(exc)
