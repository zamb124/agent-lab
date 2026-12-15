"""Контекст, вызов Sandbox и применение результата в Flows."""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
import uuid
from collections import OrderedDict
from contextvars import ContextVar
from copy import deepcopy
from dataclasses import dataclass
from typing import Never
from weakref import WeakValueDictionary

from apps.flows.config import get_settings as get_flows_settings
from apps.flows.src.flow_ui.effects import apply_capability_platform_effects
from apps.flows.src.models.execution_limits import (
    get_node_execution_wall_time_cap_seconds,
    get_remote_exec_http_timeout_seconds,
    get_remote_validate_http_timeout_seconds,
)
from apps.flows.src.runners.capability_context import capability_execution_context
from apps.flows.src.runners.tool_context_view import build_tool_context_view
from apps.flows.src.runtime.exceptions import FlowInterrupt
from apps.flows.src.runtime.flow_interface_context import current_flow_interface
from apps.flows.src.state import (
    ExecutionState,
    parse_interrupt_body_from_external_dict,
    snapshot_frozen_fields,
)
from apps.flows.src.state.execution_state import ExecutionStateValue
from apps.flows.src.state.mutation_policy import (
    USER_RETURN_FORBIDDEN_FROZEN_FIELDS,
    should_skip_field_on_user_returned_state_copy,
)
from core.capabilities import (
    CODE_SANDBOX_CPU_TIME_LIMIT_SECONDS,
    CODE_SANDBOX_DEFAULT_WALL_TIME_LIMIT_SECONDS,
    CODE_SANDBOX_FILESYSTEM_LIMIT_MB,
    CODE_SANDBOX_MEMORY_LIMIT_MB,
    CODE_SANDBOX_STDOUT_STDERR_LIMIT_BYTES,
    CapabilityExecutionContext,
    CapabilityLanguage,
    CapabilityManifest,
    CodeExecutionKind,
    CodeExecutionRequest,
    CodeExecutionResponse,
    CodeSandboxPolicy,
    CodeValidationRequest,
    CodeValidationResponse,
    filter_capabilities_by_allowed,
    locked_down_code_sandbox_policy,
    match_capability_language,
)
from core.capabilities.debug import DebugSession
from core.capabilities.models import SANDBOX_EXEC_PATH, SANDBOX_VALIDATE_PATH
from core.capabilities.source_sanitize import reject_forbidden_platform_imports
from core.capabilities.tokens import (
    CapabilityExecutionTokenClaims,
    execution_token_exp,
    issue_execution_token,
    verify_execution_token,
)
from core.clients.sandbox_client import SandboxClient
from core.clients.service_client import ServiceClient
from core.context import get_context
from core.errors import CodeExecutionRuntimeError, FrozenStateFieldError
from core.logging import get_log_context, get_logger
from core.tracing.operation_span import traced_operation
from core.types import JsonObject, JsonValue

TOOL_RUNTIME_MANIFEST_PATH = "/flows/api/v1/tool-runtime/manifest"
_GATEWAY_MANIFEST_TTL_SECONDS = 60.0

logger = get_logger(__name__)


class _CachedManifest:
    manifest: CapabilityManifest
    stored_at: float

    def __init__(self, manifest: CapabilityManifest, stored_at: float) -> None:
        self.manifest = manifest
        self.stored_at = stored_at


active_debug: ContextVar[DebugSession | None] = ContextVar("active_debug", default=None)


def _sandbox_wall_time_limit_seconds() -> int:
    return min(
        CODE_SANDBOX_DEFAULT_WALL_TIME_LIMIT_SECONDS,
        get_node_execution_wall_time_cap_seconds(),
    )


def _sandbox_cpu_time_limit_seconds(wall_time_limit_seconds: int) -> int:
    return min(CODE_SANDBOX_CPU_TIME_LIMIT_SECONDS, wall_time_limit_seconds)


def _fresh_manifest(
    cached: _CachedManifest | None, ttl_seconds: float
) -> CapabilityManifest | None:
    if cached is None:
        return None
    if time.monotonic() - cached.stored_at >= ttl_seconds:
        return None
    return cached.manifest.model_copy(deep=True)


def _frozen_fields_differ(
    returned_state: ExecutionState,
    frozen_snapshot: dict[str, ExecutionStateValue],
    *,
    returned_keys: frozenset[str],
) -> list[str]:
    """Сравнивает только ключи, которые runner реально вернул в response.state."""
    state_fields = dict(vars(returned_state))
    changed_fields: list[str] = []
    for field_name, snapshot_value in frozen_snapshot.items():
        if field_name not in returned_keys:
            continue
        if state_fields.get(field_name) != snapshot_value:
            changed_fields.append(field_name)
    return changed_fields


def _restore_frozen_fields_from_snapshot(
    returned_state: ExecutionState,
    frozen_snapshot: dict[str, ExecutionStateValue],
) -> None:
    for field_name, snapshot_value in frozen_snapshot.items():
        returned_state[field_name] = deepcopy(snapshot_value)


def _merge_returned_state_fields(
    state: ExecutionState,
    returned_state: ExecutionState,
    *,
    returned_keys: frozenset[str],
) -> None:
    """Мержит только ключи из response.state — без дефолтов model_validate для отсутствующих полей."""
    for field_name in returned_state.__class__.model_fields:
        if field_name not in returned_keys:
            continue
        if should_skip_field_on_user_returned_state_copy(field_name):
            continue
        state[field_name] = returned_state[field_name]
    for field_name, field_value in returned_state.json_extra().items():
        if should_skip_field_on_user_returned_state_copy(field_name):
            continue
        state[field_name] = field_value


async def _load_tools_manifest(client: ServiceClient, timeout: float) -> CapabilityManifest:
    # Tools-манифест не кэшируется: tool create/update/delete должен быть виден
    # sandbox-исполнению немедленно — иначе свежесозданный tool невидим внутри TTL.
    raw_tools = await client.get(
        "flows",
        TOOL_RUNTIME_MANIFEST_PATH,
        timeout=timeout,
    )
    return CapabilityManifest.model_validate(raw_tools)


def apply_runner_returned_state(
    state: ExecutionState,
    response_state: JsonObject,
    *,
    frozen_snapshot: dict[str, ExecutionStateValue] | None = None,
) -> None:
    """Применяет response.state из Sandbox к ExecutionState с проверкой неизменяемых полей."""
    returned_keys = frozenset(response_state.keys())
    returned_state = ExecutionState.model_validate(response_state)
    snapshot = frozen_snapshot if frozen_snapshot is not None else snapshot_frozen_fields(state)
    changed_frozen = _frozen_fields_differ(
        returned_state,
        snapshot,
        returned_keys=returned_keys,
    )
    forbidden_changes = [
        field_name
        for field_name in changed_frozen
        if field_name in USER_RETURN_FORBIDDEN_FROZEN_FIELDS
    ]
    if forbidden_changes:
        raise FrozenStateFieldError(
            field=forbidden_changes[0],
            reason="assign",
        )
    if changed_frozen:
        logger.warning(
            "code_execution.state_echoed_frozen_fields",
            changed_fields=changed_frozen,
        )
        _restore_frozen_fields_from_snapshot(returned_state, snapshot)
    _merge_returned_state_fields(
        state,
        returned_state,
        returned_keys=returned_keys,
    )


@dataclass(slots=True)
class FunctionProgram:
    """Одна публикация на экземпляр функции. Состояние вызова в ней не сохраняется."""

    language: str
    code: str | None
    entrypoint: str | None
    program_id: str | None = None

    def __post_init__(self) -> None:
        if self.entrypoint is not None:
            self.entrypoint = self.entrypoint.strip() or None
        if self.program_id is not None:
            self.code = None

    async def resolve(self, runner: RemoteSandboxRunner, state: ExecutionState) -> str:
        if self.program_id is None:
            if not self.code or not self.code.strip():
                raise ValueError("function source is required for publication")
            self.program_id = await runner.bind(
                self.code, state, language=self.language, entrypoint=self.entrypoint,
            )
            self.code = None
        return self.program_id


class RemoteSandboxRunner:
    """Общий для всех языков исполнитель Flows. Состояние принадлежит вызову."""

    def __init__(self, sandbox_client: SandboxClient, service_client: ServiceClient) -> None:
        self._client: SandboxClient = sandbox_client
        self._http: ServiceClient = service_client
        self._gateway_manifest: _CachedManifest | None = None
        self._publications: OrderedDict[bytes, str] = OrderedDict()
        self._publishing: WeakValueDictionary[bytes, asyncio.Lock] = WeakValueDictionary()
        self._gateway_manifest_lock: asyncio.Lock = asyncio.Lock()

    async def _load_gateway_manifest(self, timeout: float) -> CapabilityManifest:
        cached = _fresh_manifest(self._gateway_manifest, _GATEWAY_MANIFEST_TTL_SECONDS)
        if cached is not None:
            return cached
        async with self._gateway_manifest_lock:
            cached = _fresh_manifest(self._gateway_manifest, _GATEWAY_MANIFEST_TTL_SECONDS)
            if cached is not None:
                return cached
            manifest = await self._client.manifest(timeout=timeout)
            self._gateway_manifest = _CachedManifest(manifest, time.monotonic())
            return manifest.model_copy(deep=True)

    async def manifest(
        self,
        *,
        allowed_capabilities: list[str] | None = None,
    ) -> CapabilityManifest:
        """Merged manifest (gateway + flows tool-runtime), отфильтрованный по token grant."""
        # Gateway без AuthMiddleware: только platform caps + builtins.
        # Company tools — с текущего flows context (signed headers), иначе
        # sandbox не видит только что созданный tool_repository row.
        manifest_timeout = float(_sandbox_wall_time_limit_seconds()) + 15.0
        gateway = await self._load_gateway_manifest(manifest_timeout)
        tools = await _load_tools_manifest(self._http, manifest_timeout)
        by_name = {capability.name: capability for capability in gateway.capabilities}
        by_name.update({capability.name: capability for capability in tools.capabilities})
        manifest = CapabilityManifest(
            version=gateway.version,
            capabilities=[by_name[name] for name in sorted(by_name)],
        )
        return filter_capabilities_by_allowed(
            manifest,
            allowed_capabilities=allowed_capabilities,
        )

    async def validate(
        self,
        *,
        language: CapabilityLanguage,
        code: str,
        entrypoint: str | None,
        kind: CodeExecutionKind,
        flow_id: str | None = None,
        branch_id: str | None = None,
    ) -> CodeValidationResponse:
        context = self._validation_context(flow_id=flow_id, branch_id=branch_id)
        request = await self._source(context, kind=kind, language=language, code=code, entrypoint=entrypoint)
        return await self._publish(request)

    async def _source(
        self, context: CapabilityExecutionContext, *, kind: CodeExecutionKind,
        language: CapabilityLanguage, code: str, entrypoint: str | None,
    ) -> CodeValidationRequest:
        claims = verify_execution_token(context.execution_token)
        manifest = await self.manifest(
            allowed_capabilities=claims.allowed_capabilities
        )
        return CodeValidationRequest(
            kind=kind,
            language=language,
            code=reject_forbidden_platform_imports(code),
            entrypoint=entrypoint,
            wall_time_limit_seconds=_sandbox_wall_time_limit_seconds(),
            sandbox=self._sandbox_policy(),
            context=context,
            capability_manifest=manifest,
        )

    async def _publish(self, request: CodeValidationRequest) -> CodeValidationResponse:
        manifest = request.capability_manifest
        methods = [
            (item.name, item.sdk_namespace, item.sdk_method)
            for item in sorted(manifest.capabilities, key=lambda method: method.name)
        ]
        key = hashlib.sha256(json.dumps([
            request.context.company_id, request.debug, request.language, request.code, request.entrypoint, manifest.version, methods,
        ], ensure_ascii=False).encode()).digest()
        async with self._publishing.setdefault(key, asyncio.Lock()):
            program_id = self._publications.get(key)
            if program_id is not None:
                self._publications.move_to_end(key)
                return CodeValidationResponse(valid=True, program_id=program_id)
            result = await self._submit(request)
            if result.program_id is not None:
                self._publications[key] = result.program_id
                if len(self._publications) > 1024:
                    _ = self._publications.popitem(last=False)
            return result

    async def _submit(self, request: CodeValidationRequest) -> CodeValidationResponse:
        context = request.context
        async with traced_operation(
            "flows.sandbox_exec.validate",
            event_type="code_execution.validate_requested",
            operation_category="code_execution",
            resource_type="flow",
            resource_id=context.flow_id,
            extra_attributes={
                "platform.sandbox_exec.language": request.language,
                "platform.sandbox_exec.kind": request.kind,
                "platform.sandbox_exec.entrypoint": request.entrypoint or "<first_function>",
                "platform.sandbox_exec.service": "sandbox",
                "platform.sandbox_exec.path": SANDBOX_VALIDATE_PATH,
                "platform.flow.branch_id": context.branch_id,
                "platform.flow.session_id": context.session_id,
                "platform.flow.task_id": context.task_id,
                "platform.flow.context_id": context.context_id,
                "platform.sandbox_exec.sandbox_profile": request.sandbox.profile,
                "platform.sandbox_exec.sandbox_memory_limit_mb": request.sandbox.limits.memory_limit_mb,
                "platform.sandbox_exec.sandbox_network": request.sandbox.network.mode,
            },
        ):
            return await self._client.validate(
                request, timeout=get_remote_validate_http_timeout_seconds()
            )

    async def bind(
        self, code: str, state: ExecutionState, *, language: str, entrypoint: str | None,
    ) -> str:
        known = match_capability_language(language)
        if known is None:
            raise ValueError(f"Unsupported code language: {language}")
        context = capability_execution_context(state)
        source = await self._source(context, kind="tool", language=known, code=code, entrypoint=entrypoint)
        source.debug = active_debug.get() is not None
        publication = await self._publish(source)
        if publication.program_id is None:
            self._raise_execution_failed(CodeExecutionResponse(status="failed", error=publication.error), known)
        return publication.program_id

    async def execute(
        self, program_id: str, args: JsonObject, state: ExecutionState, *, language: str,
    ) -> JsonValue:
        known = match_capability_language(language)
        if known is None:
            raise ValueError(f"Unsupported code language: {language}")
        context = capability_execution_context(state)
        request = CodeExecutionRequest(
            debug=active_debug.get(), program_id=program_id, args=args, state=build_tool_context_view(state), context=context,
            timeout_seconds=_sandbox_wall_time_limit_seconds(),
        )
        frozen_snapshot = snapshot_frozen_fields(state)
        async with traced_operation(
            "flows.sandbox_exec.execute",
            event_type="code_execution.execute_requested",
            operation_category="code_execution",
            resource_type="flow",
            resource_id=state.session_flow_id,
            extra_attributes={
                "platform.sandbox_exec.program_id": request.program_id,
                "platform.sandbox_exec.language": language,
                "platform.sandbox_exec.service": "sandbox",
                "platform.sandbox_exec.path": SANDBOX_EXEC_PATH,
                "platform.flow.branch_id": state.branch_id,
                "platform.flow.session_id": state.session_id,
                "platform.flow.task_id": state.task_id,
                "platform.flow.context_id": state.context_id,
            },
        ):
            response = await self._client.execute(
                request, timeout=get_remote_exec_http_timeout_seconds()
            )
        if response.status == "failed":
            self._raise_execution_failed(response, known)
        apply_runner_returned_state(state, response.state, frozen_snapshot=frozen_snapshot)
        if response.platform_effects:
            # UI-эффекты адресуют слоты и страницы интерфейса, поэтому допустимы
            # только внутри исполнения Flow; standalone-запуск tool без эффектов легален.
            apply_capability_platform_effects(
                state,
                response.platform_effects,
                context=context,
                manifest=await self.manifest(allowed_capabilities=verify_execution_token(context.execution_token).allowed_capabilities),
                interface=current_flow_interface(),
            )
        if response.status == "interrupted":
            self._raise_interrupted(response, known)
        return None if response.state_returned else response.result

    def _sandbox_policy(self) -> CodeSandboxPolicy:
        wall_time_limit_seconds = _sandbox_wall_time_limit_seconds()
        return locked_down_code_sandbox_policy(
            wall_time_limit_seconds=wall_time_limit_seconds,
            cpu_time_limit_seconds=_sandbox_cpu_time_limit_seconds(wall_time_limit_seconds),
            memory_limit_mb=CODE_SANDBOX_MEMORY_LIMIT_MB,
            filesystem_limit_mb=CODE_SANDBOX_FILESYSTEM_LIMIT_MB,
            stdout_stderr_limit_bytes=CODE_SANDBOX_STDOUT_STDERR_LIMIT_BYTES,
        )

    def _validation_context(
        self,
        *,
        flow_id: str | None,
        branch_id: str | None,
    ) -> CapabilityExecutionContext:
        context = get_context()
        if context is None or context.active_company is None:
            raise ValueError("Remote code validation requires Context with active_company")
        company_id = context.active_company.company_id
        user_id = context.user.user_id
        settings = get_flows_settings()
        log_context = get_log_context()
        request_id = log_context.get("request_id")
        request_id_value = (
            request_id if isinstance(request_id, str) and request_id.strip() else None
        )
        flow_id_value = (
            flow_id.strip() if isinstance(flow_id, str) and flow_id.strip() else "code-validation"
        )
        branch_id_value = (
            branch_id.strip() if isinstance(branch_id, str) and branch_id.strip() else "default"
        )
        context_id = str(uuid.uuid4())
        task_id = str(uuid.uuid4())
        session_id = f"{flow_id_value}:validation:{context_id}"
        namespace_raw = (context.active_namespace or "").strip()
        namespace = namespace_raw if namespace_raw and namespace_raw != "default" else None
        claims = CapabilityExecutionTokenClaims(
            company_id=company_id,
            user_id=user_id,
            flow_id=flow_id_value,
            branch_id=branch_id_value,
            session_id=session_id,
            task_id=task_id,
            context_id=context_id,
            channel="code_validation",
            request_id=request_id_value,
            namespace=namespace,
            exp=execution_token_exp(settings.capability_execution_token_ttl_seconds),
        )
        token = issue_execution_token(claims)
        return CapabilityExecutionContext(
            execution_token=token,
            company_id=company_id,
            user_id=user_id,
            flow_id=flow_id_value,
            branch_id=branch_id_value,
            session_id=session_id,
            task_id=task_id,
            context_id=context_id,
            channel="code_validation",
            request_id=request_id_value,
            trace_id=context.trace_id,
            namespace=namespace,
        )

    def _raise_execution_failed(self, response: CodeExecutionResponse, language: CapabilityLanguage) -> Never:
        error = response.error
        if error is None:
            raise CodeExecutionRuntimeError(
                language=language,
                service="sandbox",
                stage="unknown",
                message="Sandbox returned failed status without error envelope",
                exception_type="CodeExecutionFailure",
            )
        logger.error(
            "code_execution.failed",
            language=language,
            runner_service=error.service,
            stage=error.stage,
            exception_type=error.exception_type,
            request_id=error.request_id,
            trace_id=error.trace_id,
        )
        raise CodeExecutionRuntimeError(
            language=language,
            service=error.service,
            stage=error.stage,
            message=error.message,
            exception_type=error.exception_type,
            traceback=error.traceback,
            stdout=error.stdout,
            stderr=error.stderr,
            request_id=error.request_id,
            trace_id=error.trace_id,
        )

    def _raise_interrupted(self, response: CodeExecutionResponse, language: CapabilityLanguage) -> Never:
        interrupt = response.interrupt
        if interrupt is None:
            raise CodeExecutionRuntimeError(
                language=language,
                service="sandbox",
                stage="interrupt",
                message="Sandbox returned interrupted status without interrupt envelope",
                exception_type="CodeExecutionInterruptError",
            )
        raise FlowInterrupt(
            body=parse_interrupt_body_from_external_dict(interrupt.body),
            correlation_id=uuid.UUID(interrupt.correlation_id)
            if interrupt.correlation_id is not None
            else None,
        )
