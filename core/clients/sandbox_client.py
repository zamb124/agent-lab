"""HTTP client for the sandbox service on top of ServiceClient."""

from __future__ import annotations

import hashlib
import json
from time import perf_counter
from typing import NoReturn
from uuid import UUID, uuid4

from fastapi import WebSocket

from core.cache.ttl_model_cache import TtlModelCache
from core.capabilities import (
    CAPABILITY_LANGUAGES,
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
from core.capabilities.codegen import CodegenSnapshot
from core.capabilities.lsp_workspace import LanguageSdk, build_lsp_workspace
from core.capabilities.models import (
    SANDBOX_ANALYZE_PATH,
    SANDBOX_CAPABILITIES_PREFIX,
    SANDBOX_CAPABILITY_CALL_PATH,
    SANDBOX_EXEC_PATH,
    SANDBOX_GUEST_PREFIX,
    SANDBOX_LSP_PREFIX,
    SANDBOX_VALIDATE_PATH,
    DelegatedRead,
)
from core.capabilities.tokens import sign_sandbox_request
from core.clients.redis_client import RedisClient
from core.clients.service_client import ServiceClient, ServiceClientError
from core.clients.service_websocket import proxy_service_websocket
from core.code_contract import CodeContractAnalyzeRequest, CodeContractAnalyzeResponse
from core.context.context import require_active_company
from core.errors.boundary import (
    InvalidOperationArguments,
    PlatformAccessDeniedError,
    PlatformConflictError,
)
from core.logging import get_logger
from core.models import StrictBaseModel
from core.sandbox.guest.models import (
    GuestRebuildRequest,
    GuestRebuildResponse,
    SandboxGuestLogsResponse,
    SandboxGuestStatusResponse,
    SandboxGuestUnavailableError,
)
from core.types import JsonObject, parse_json_object, require_json_object

logger = get_logger(__name__)


def _lsp_trace(session_id: str) -> str:
    # Matches sandbox_protocol::hash. Never log the one-use WebSocket credential.
    return "sha256:" + hashlib.sha256(session_id.encode()).hexdigest()


def reraise_project_error(exc: ServiceClientError) -> NoReturn:
    if exc.status_code is None:
        raise SandboxGuestUnavailableError(
            f"sandbox is unreachable: {exc}"
        ) from exc
    status = exc.status_code
    if status not in (400, 403, 404, 409, 503, 504) or not exc.response_text:
        raise exc
    try:
        payload = parse_json_object(exc.response_text, "sandbox project error")
    except ValueError:
        raise exc from None
    detail = payload.get("detail")
    if not isinstance(detail, str) or not detail:
        raise exc
    if status in (503, 504):
        raise SandboxGuestUnavailableError(detail) from exc
    if status == 400:
        raise ValueError(detail) from exc
    if status == 404:
        raise LookupError(detail) from exc
    code = payload.get("code" if status == 403 else "error_code")
    if not isinstance(code, str) or not code:
        raise exc
    if status == 403:
        raise PlatformAccessDeniedError(detail, error_code=code) from exc
    raise PlatformConflictError(detail, error_code=code) from exc


def _project_headers(action: str, runtime_id: str) -> dict[str, str]:
    body = json.dumps({"runtime_id": runtime_id, "company_id": require_active_company().company_id})
    envelope = sign_sandbox_request(f"sandbox.project.{action}", body)
    return {"X-Sandbox-Project": json.dumps(envelope, separators=(",", ":"))}


class ToolSources(StrictBaseModel):
    sources: list[str]


class FlowCommand(StrictBaseModel):
    tool_id: str
    request_id: UUID
    deadline: int


class SandboxClient:
    """Typed client for sandbox execution, validation, capabilities and guest programs."""

    def __init__(self, service_client: ServiceClient, redis_client: RedisClient) -> None:
        self._http: ServiceClient = service_client
        # The public SDK manifest is language-specific. Source, schema, user
        # bindings and one-shot LSP sessions are always built for each request.
        self._sdks: dict[CapabilityLanguage, TtlModelCache[LanguageSdk]] = {
            language: TtlModelCache(
                name="sandbox.sdk", model_type=LanguageSdk,
                redis_client_factory=lambda: redis_client,
            )
            for language in CAPABILITY_LANGUAGES
        }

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

    async def analyze(self, request: CodeContractAnalyzeRequest) -> CodeContractAnalyzeResponse:
        raw = await self._http.post(
            "sandbox",
            SANDBOX_ANALYZE_PATH,
            json=request.model_dump(mode="json"),
            timeout=8.0,
        )
        return CodeContractAnalyzeResponse.model_validate(raw)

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
        started = perf_counter()
        stage = "sdk"
        try:
            workspace = build_lsp_workspace(await self._sdk(request.language), request)
            ready = perf_counter()
            stage = "create"
            raw = await self._http.post(
                "sandbox",
                f"{SANDBOX_LSP_PREFIX}/session",
                json=sign_sandbox_request("sandbox.lsp", workspace.model_dump_json()),
                timeout=60.0,
            )
        except ServiceClientError as exc:
            logger.warning(
                "sandbox.lsp.session_failed", language=request.language, stage=stage,
                status=exc.status_code, elapsed_ms=round((perf_counter() - started) * 1000),
            )
            raise
        session = CodeLspSession.model_validate(raw)
        logger.info(
            "sandbox.lsp.session_created", language=request.language, lsp_trace=_lsp_trace(session.session_id),
            sdk_ms=round((ready - started) * 1000), elapsed_ms=round((perf_counter() - started) * 1000),
        )
        return session

    async def connect_lsp(
        self, websocket: WebSocket, language: CapabilityLanguage, session_id: UUID
    ) -> None:
        prefix = f"{SANDBOX_LSP_PREFIX}/{language}"
        started = perf_counter()
        trace = _lsp_trace(str(session_id))
        try:
            _ = await self._http.get("sandbox", f"{prefix}/session/{session_id}", timeout=10.0)
        except ServiceClientError as exc:
            logger.warning(
                "sandbox.lsp.attach_failed", language=language, lsp_trace=trace, status=exc.status_code,
                elapsed_ms=round((perf_counter() - started) * 1000),
            )
            await websocket.accept()
            if exc.status_code == 404:
                await websocket.close(code=1008, reason="session_expired")
                return
            await websocket.close(code=1011)
            raise
        logger.info(
            "sandbox.lsp.session_checked", language=language, lsp_trace=trace,
            elapsed_ms=round((perf_counter() - started) * 1000),
        )
        await proxy_service_websocket(websocket, "sandbox", f"{prefix}/ws/{session_id}")

    async def manifest(self, *, timeout: float = 30) -> CapabilityManifest:
        raw = await self._http.get(
            "sandbox", f"{SANDBOX_CAPABILITIES_PREFIX}/manifest", timeout=timeout
        )
        return CapabilityManifest.model_validate(raw)

    async def codegen_snapshot(self, language: CapabilityLanguage, allowed: frozenset[str]) -> CodegenSnapshot:
        names = {
            name for name in allowed
            if name not in {"sandbox.codegen", "tools.sandbox_codegen", "platform.request", "tools.call"}
            and not name.startswith("tools.local_")
        }
        raw = await self._http.post(
            "sandbox", f"{SANDBOX_CAPABILITIES_PREFIX}/manifest",
            json={"language": language, "names": sorted(names)}, timeout=30,
        )
        snapshot = CodegenSnapshot.model_validate(raw)
        definitions = snapshot.manifest.capabilities
        issued = {cap.name for cap in definitions if language in cap.languages}
        if len(issued) != len(definitions) or issued != snapshot.methods.keys() or not issued <= names:
            raise PlatformAccessDeniedError("Inconsistent codegen catalog")
        return snapshot

    async def tool_sources(self, language: CapabilityLanguage, tool_ids: list[str]) -> list[str]:
        response = await self._http.post(
            "sandbox", f"{SANDBOX_CAPABILITIES_PREFIX}/tool-sources",
            json={"language": language, "tool_ids": list(tool_ids)}, timeout=10,
        )
        sources = ToolSources.model_validate(response).sources
        if len(sources) != len(tool_ids) or any(not source.strip() for source in sources):
            raise ValueError("Incomplete Sandbox SDK templates")
        return sources

    async def get_documentation(self, language: CapabilityLanguage) -> CapabilityDocumentation:
        sdk = await self._sdk(language)
        return sdk.documentation.model_copy(deep=True)

    async def _sdk(self, language: CapabilityLanguage) -> LanguageSdk:
        return await self._sdks[language].get_or_build(
            enabled=True, key=f"sandbox:sdk:v1:{language}", ttl_seconds=60,
            builder=lambda: self._fetch_sdk(language),
        )

    async def _fetch_sdk(self, language: CapabilityLanguage) -> LanguageSdk:
        raw = await self._http.get(
            "sandbox",
            f"{SANDBOX_CAPABILITIES_PREFIX}/documentation",
            params={"language": language},
            timeout=30.0,
        )
        if not isinstance(raw, dict):
            raise RuntimeError("capability documentation response must be an object")
        docs = CapabilityDocumentation.model_validate(raw)
        if docs.language != language:
            raise ValueError("Sandbox returned documentation for a different language")
        return LanguageSdk(documentation=docs)

    async def call(
        self,
        request: CapabilityCallRequest,
        *,
        timeout: float = 120,
    ) -> CapabilityCallResponse:
        """Execute a capability that must complete without a graph interrupt."""
        return self._completed(await self.invoke(request, timeout=timeout))

    @staticmethod
    def _completed(response: CapabilityCallResponse) -> CapabilityCallResponse:
        if response.status != "ok":
            raise RuntimeError(f"Expected a completed capability, got {response.status!r}")
        return response

    @staticmethod
    def _signed_tool(request: CapabilityCallRequest, request_id: UUID) -> JsonObject:
        payload = json.dumps({
            "request_id": str(request_id), "request": request.model_dump(mode="json"),
        }, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        return require_json_object(sign_sandbox_request("sandbox.tool", payload), "signed tool")

    async def read_connected(self, request: DelegatedRead) -> JsonObject:
        payload = sign_sandbox_request("sandbox.read", request.model_dump_json())
        raw = await self._dispatch(require_json_object(payload, "signed read"), 60)
        response = self._completed(CapabilityCallResponse.model_validate(raw))
        if response.platform_effects or response.interrupt or response.state:
            raise PermissionError("Unexpected effects from connected read")
        return require_json_object(response.result, request.operation)

    async def run_tool(self, request: CapabilityCallRequest, *, timeout: float) -> CapabilityCallResponse | FlowCommand:
        request_id = uuid4()
        raw = await self._dispatch(self._signed_tool(request, request_id), timeout)
        if "request_id" in raw:
            command = FlowCommand.model_validate(raw)
            if command.request_id != request_id or request.name != f"tools.{command.tool_id}":
                raise PermissionError("Unexpected Sandbox flow command")
            return command
        return CapabilityCallResponse.model_validate(raw)

    async def invoke(self, request: CapabilityCallRequest, *, timeout: float) -> CapabilityCallResponse:
        """Pass through the complete response, including graph interrupts."""
        payload = require_json_object(request.model_dump(mode="json"), "CapabilityCallRequest")
        return CapabilityCallResponse.model_validate(await self._dispatch(payload, timeout))

    async def _dispatch(self, payload: JsonObject, timeout: float) -> JsonObject:
        if timeout <= 0:
            raise ValueError("timeout must be positive")
        try:
            raw = await self._http.post("sandbox", SANDBOX_CAPABILITY_CALL_PATH, json=payload, timeout=timeout)
        except ServiceClientError as exc:
            if exc.status_code != 400 or not exc.response_text:
                raise
            try:
                body = parse_json_object(exc.response_text, "sandbox.call error")
            except ValueError:
                raise exc from None
            detail = body.get("detail")
            if body.get("error_code") != InvalidOperationArguments.error_code or not isinstance(detail, str) or not detail:
                raise
            raise InvalidOperationArguments(detail) from exc
        return require_json_object(raw, "sandbox.call")

    async def rebuild(self, body: GuestRebuildRequest) -> GuestRebuildResponse:
        try:
            raw = await self._http.post(
                "sandbox",
                f"{SANDBOX_GUEST_PREFIX}/rebuild",
                json=sign_sandbox_request("sandbox.project", body.model_dump_json()),
                timeout=600.0,
            )
        except ServiceClientError as exc:
            reraise_project_error(exc)
        return GuestRebuildResponse.model_validate(require_json_object(raw, "guest.rebuild"))

    async def status(self, runtime_id: str) -> SandboxGuestStatusResponse:
        try:
            raw = await self._http.get(
                "sandbox",
                f"{SANDBOX_GUEST_PREFIX}/runtimes/{runtime_id}",
                headers=_project_headers("status", runtime_id),
                timeout=30.0,
            )
        except ServiceClientError as exc:
            reraise_project_error(exc)
        return SandboxGuestStatusResponse.model_validate(
            require_json_object(raw, "guest.status")
        )

    async def logs(
        self,
        runtime_id: str,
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
                f"{SANDBOX_GUEST_PREFIX}/runtimes/{runtime_id}/logs",
                headers=_project_headers("logs", runtime_id),
                timeout=30.0,
                params=params if params else None,
            )
        except ServiceClientError as exc:
            reraise_project_error(exc)
        return SandboxGuestLogsResponse.model_validate(
            require_json_object(raw, "guest.logs")
        )

    async def drop(self, runtime_id: str) -> None:
        try:
            _ = await self._http.delete(
                "sandbox",
                f"{SANDBOX_GUEST_PREFIX}/runtimes/{runtime_id}",
                headers=_project_headers("drop", runtime_id),
                timeout=60.0,
            )
        except ServiceClientError as exc:
            reraise_project_error(exc)
