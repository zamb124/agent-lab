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
from dataclasses import dataclass, field
from typing import Never

from apps.flows.config import get_settings as get_flows_settings
from apps.flows.src.flow_ui.effects import apply_capability_platform_effects
from apps.flows.src.models.execution_limits import (
    get_remote_exec_http_timeout_seconds,
    get_remote_validate_http_timeout_seconds,
    get_sandbox_wall_time_limit_seconds,
)
from apps.flows.src.runners.capability_context import capability_execution_context
from apps.flows.src.runners.tool_context_view import build_tool_context_view
from apps.flows.src.runners.tool_manifest import program_capabilities, program_scope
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
    CapabilityExecutionContext,
    CapabilityLanguage,
    CapabilityManifest,
    CodeExecutionErrorEnvelope,
    CodeExecutionKind,
    CodeExecutionRequest,
    CodeValidationRequest,
    CodeValidationResponse,
    filter_capabilities_by_allowed,
    match_capability_language,
)
from core.capabilities.debug import DebugSession
from core.capabilities.models import (
    SANDBOX_EXEC_PATH,
    SANDBOX_VALIDATE_PATH,
    function_sandbox_policy,
)
from core.capabilities.tokens import (
    CapabilityExecutionTokenClaims,
    execution_token_exp,
    issue_execution_token,
    verify_execution_token,
)
from core.clients.redis_client import RedisClient
from core.clients.sandbox_client import SandboxClient
from core.context import get_context
from core.errors import CodeExecutionRuntimeError, FrozenStateFieldError
from core.logging import get_log_context, get_logger
from core.tracing.operation_span import traced_operation
from core.types import JsonObject, JsonValue
from core.utils.keyed_locks import KeyedLocks

_GATEWAY_MANIFEST_TTL_SECONDS = 60.0

logger = get_logger(__name__)


class _CachedManifest:
    manifest: CapabilityManifest
    stored_at: float

    def __init__(self, manifest: CapabilityManifest, stored_at: float) -> None:
        self.manifest = manifest
        self.stored_at = stored_at


active_debug: ContextVar[DebugSession | None] = ContextVar("active_debug", default=None)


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
    bindings: dict[str, JsonObject] = field(default_factory=dict)
    _binding: asyncio.Lock = field(default_factory=asyncio.Lock, init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        if self.entrypoint is not None:
            self.entrypoint = self.entrypoint.strip() or None
        if self.program_id is not None:
            self.code = None

    async def resolve(self, runner: RemoteSandboxRunner, state: ExecutionState) -> str:
        if self.program_id is not None:
            return self.program_id
        async with self._binding:
            if self.program_id is not None:
                return self.program_id
            if not self.code or not self.code.strip():
                raise ValueError("function source is required for publication")
            self.program_id = await runner.bind(
                self.code, state, language=self.language, entrypoint=self.entrypoint, bindings=self.bindings,
            )
            self.code = None
            return self.program_id


@dataclass(slots=True)
class PublicationRefresh:
    """One explicit refresh revalidates each distinct SDK build once across the graph."""

    validated: set[bytes] = field(default_factory=set)


class RemoteSandboxRunner:
    """Общий для всех языков исполнитель Flows. Состояние принадлежит вызову."""

    def __init__(self, sandbox_client: SandboxClient, redis_client: RedisClient) -> None:
        self._redis: RedisClient = redis_client
        self._client: SandboxClient = sandbox_client
        self._gateway_manifest: _CachedManifest | None = None
        self._publications: OrderedDict[bytes, str] = OrderedDict()
        self._publishing: KeyedLocks[bytes] = KeyedLocks()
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
        restrict_capabilities: bool = False,
        bindings: dict[str, JsonObject] | None = None,
    ) -> CapabilityManifest:
        """Combine the platform SDK with the saved program's private dependencies."""
        manifest_timeout = float(get_sandbox_wall_time_limit_seconds()) + 15.0
        gateway = await self._load_gateway_manifest(manifest_timeout)
        tools = program_capabilities(bindings) if bindings else []
        by_name = {capability.name: capability for capability in gateway.capabilities}
        for tool in tools:
            if tool.name in by_name:
                raise ValueError(f"Ambiguous company tool {tool.name}")
            by_name[tool.name] = tool
        manifest = CapabilityManifest(
            version=gateway.version,
            capabilities=[by_name[name] for name in sorted(by_name)],
        )
        return filter_capabilities_by_allowed(
            manifest,
            allowed_capabilities=allowed_capabilities, restrict_capabilities=restrict_capabilities,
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
        refresh: PublicationRefresh | None = None,
        bindings: dict[str, JsonObject] | None = None,
    ) -> CodeValidationResponse:
        context = self._validation_context(flow_id=flow_id, branch_id=branch_id)
        request = await self._source(context, kind=kind, language=language, code=code, entrypoint=entrypoint, bindings=bindings)
        return await self._publish(request, refresh=refresh)

    async def _source(
        self, context: CapabilityExecutionContext, *, kind: CodeExecutionKind,
        language: CapabilityLanguage, code: str, entrypoint: str | None,
        bindings: dict[str, JsonObject] | None,
    ) -> CodeValidationRequest:
        claims = verify_execution_token(context.execution_token)
        manifest = await self.manifest(
            allowed_capabilities=claims.allowed_capabilities, restrict_capabilities=claims.restrict_capabilities,
            bindings=bindings,
        )
        wall_time = get_sandbox_wall_time_limit_seconds()
        return CodeValidationRequest(
            kind=kind,
            language=language,
            code=code,
            entrypoint=entrypoint,
            wall_time_limit_seconds=wall_time,
            sandbox=function_sandbox_policy(wall_time),
            context=context,
            capability_manifest=manifest,
        )

    async def _publish(
        self, request: CodeValidationRequest, *, refresh: PublicationRefresh | None = None,
    ) -> CodeValidationResponse:
        manifest = request.capability_manifest
        methods = [
            (item.name, item.sdk_namespace, item.sdk_method)
            for item in sorted(manifest.capabilities, key=lambda method: method.name)
        ]
        key = hashlib.sha256(json.dumps([
            request.context.company_id, request.kind, request.debug, request.language, request.code,
            request.entrypoint, manifest.version, methods, request.sandbox.model_dump(mode="json"),
        ], ensure_ascii=False).encode()).digest()
        async with self._publishing[key]:
            # A release refresh must consult the current Sandbox even if Flows
            # has outlived it. Do not retain an invalidated ID after a failed build.
            if refresh is not None and key not in refresh.validated:
                _ = self._publications.pop(key, None)
            program_id = self._publications.get(key)
            if program_id is not None:
                self._publications.move_to_end(key)
                return CodeValidationResponse(valid=True, program_id=program_id)
            result = await self._submit(request)
            if result.program_id is not None:
                if refresh is not None:
                    refresh.validated.add(key)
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
                "platform.sandbox_exec.entrypoint": request.entrypoint or "<single_function>",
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
        bindings: dict[str, JsonObject] | None = None,
    ) -> str:
        known = match_capability_language(language)
        if known is None:
            raise ValueError(f"Unsupported code language: {language}")
        context = capability_execution_context(state)
        source = await self._source(context, kind="tool", language=known, code=code, entrypoint=entrypoint, bindings=bindings)
        source.debug = active_debug.get() is not None
        publication = await self._publish(source)
        if publication.program_id is None:
            self._raise_execution_failed(publication.error, known)
        return publication.program_id

    async def execute(
        self, program_id: str, args: JsonObject, state: ExecutionState, *, language: str,
        bindings: dict[str, JsonObject] | None = None,
    ) -> JsonValue:
        known = match_capability_language(language)
        if known is None:
            raise ValueError(f"Unsupported code language: {language}")
        context = capability_execution_context(state)
        request = CodeExecutionRequest(
            debug=active_debug.get(), program_id=program_id, args=args, state=build_tool_context_view(state), context=context,
            timeout_seconds=get_sandbox_wall_time_limit_seconds(),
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
            timeout = get_remote_exec_http_timeout_seconds()
            async with program_scope(self._redis, context, bindings, int(timeout) + 1) as scoped:
                request.context = scoped
                response = await self._client.execute(request, timeout=timeout)
        if response.error is not None:
            self._raise_execution_failed(response.error, known)
        apply_runner_returned_state(state, response.state, frozen_snapshot=frozen_snapshot)
        if response.platform_effects:
            # UI-эффекты адресуют слоты и страницы интерфейса, поэтому допустимы
            # только внутри исполнения Flow; standalone-запуск tool без эффектов легален.
            claims = verify_execution_token(context.execution_token)
            apply_capability_platform_effects(
                state,
                response.platform_effects,
                context=context,
                manifest=await self.manifest(
                    allowed_capabilities=claims.allowed_capabilities, restrict_capabilities=claims.restrict_capabilities,
                ),
                interface=current_flow_interface(),
            )
        interrupt = response.interrupt
        if interrupt is not None:
            raise FlowInterrupt(
                body=parse_interrupt_body_from_external_dict(interrupt.body),
                correlation_id=uuid.UUID(interrupt.correlation_id) if interrupt.correlation_id is not None else None,
            )
        return None if response.state_returned else response.result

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

    def _raise_execution_failed(self, error: CodeExecutionErrorEnvelope | None, language: CapabilityLanguage) -> Never:
        if error is None:
            raise ValueError("Missing publication error")
        logger.error(
            "code_execution.failed",
            language=language,
            runner_service=error.service,
            stage=error.stage,
            exception_type=error.exception_type,
            request_id=error.request_id,
            trace_id=error.trace_id,
        )
        raise CodeExecutionRuntimeError(language=language, envelope=error)
