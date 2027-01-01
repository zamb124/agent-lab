"""Контракт однократной доменной операции с подтверждённым контекстом."""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from hashlib import sha256
from hmac import compare_digest
from uuid import UUID, uuid4

from fastapi import HTTPException, Request
from pydantic import TypeAdapter, ValidationError

from core.authz.models import AuthzObject
from core.authz.service import AuthzService
from core.capabilities import (
    CapabilityCallRequest,
    CapabilityCallResponse,
    PlatformEffect,
    PlatformEffectEnvelope,
    PlatformEffectOrigin,
    verify_execution_context,
)
from core.capabilities.cancellation import TaskCancellation
from core.capabilities.codegen import CodegenAttemptsExhausted
from core.capabilities.models import DelegatedRead
from core.capabilities.tokens import assert_capability_allowed, execution_identity_digest
from core.clients.redis_client import RedisClient
from core.clients.service_client import ServiceClientError
from core.errors.boundary import InvalidOperationArguments, PlatformUnavailableError
from core.mail.exceptions import MailError
from core.mail.http_errors import raise_http_for_mail_error
from core.models import StrictBaseModel
from core.tracing import attributes as tracing_attr
from core.tracing.context import (
    reset_current_trace_context,
    set_current_trace_context,
)
from core.tracing.operation_span import traced_operation
from core.tracing.tracer import get_tracer
from core.types import (
    JsonObject,
    JsonValue,
)
from core.utils.time import utcnow
from core.websocket.command_router import WsCommandError


def issue_platform_effect(request: CapabilityCallRequest, effect: PlatformEffect) -> PlatformEffectEnvelope:
    effect_id = str(uuid4())
    call_id = str(uuid4())
    context = request.context
    causation_id = context.source_tool_call_id or call_id
    return PlatformEffectEnvelope(
        effect_id=effect_id,
        issued_at=utcnow(),
        origin=PlatformEffectOrigin(
            capability_call_id=call_id,
            causation_id=causation_id,
            capability_name=request.name,
            execution_identity_sha256=execution_identity_digest(context),
            company_id=context.company_id,
            flow_id=context.flow_id,
            branch_id=context.branch_id,
            session_id=context.session_id,
            task_id=context.task_id,
            context_id=context.context_id,
            source_node_id=context.source_node_id,
            source_tool_call_id=context.source_tool_call_id,
        ),
        effect=effect,
    )


class DomainOperation(StrictBaseModel):
    operation: str
    request: CapabilityCallRequest

    def target(self) -> CapabilityCallRequest:
        return self.request.model_copy(update={"name": self.operation})


async def admitted_operation(
    request: Request, redis: RedisClient, authz: AuthzService, owner: str,
) -> DomainOperation:
    command = await admitted_action(request, redis, authz, owner)
    if isinstance(command, DelegatedRead):
        raise HTTPException(status_code=403, detail="Unexpected connected read")
    return command


_ACTION = TypeAdapter(DomainOperation | DelegatedRead)


async def admitted_action(
    request: Request, redis: RedisClient, authz: AuthzService, owner: str,
) -> DomainOperation | DelegatedRead:
    """Verify the exact bytes admitted by Sandbox before parsing any domain input."""
    try:
        ticket = UUID(request.headers.get("X-Operation-Id", ""))
    except ValueError as exc:
        raise HTTPException(status_code=403, detail="Invalid operation") from exc
    digest = await redis.getdel(f"sandbox:{owner}:{ticket}")
    if digest is None:
        raise HTTPException(status_code=403, detail="Missing or expired operation")
    body = await request.body()
    if not compare_digest(digest, "sha256:" + sha256(body).hexdigest()):
        raise HTTPException(status_code=403, detail="Operation mismatch")
    command = _ACTION.validate_json(body)
    if isinstance(command, DelegatedRead):
        await authz.require_can_view(
            AuthzObject.company(command.company_id), user_id=command.user_id
        )
        return command
    call = command.request
    claims = verify_execution_context(call.context)
    assert_capability_allowed(claims, call.name)
    if owner == "office" and claims.public_embed_session_id is not None:
        # The visitor receives only this operation. Office checks the owner and
        # signed upload session on every file, including continuation cursors.
        if (not claims.is_search_attachment_reader or call.name != "tools.read_file"
                or command.operation != "files.read"):
            raise HTTPException(status_code=403, detail="Invalid search attachment operation")
    elif call.name.startswith("tools."):
        if not claims.user_id:
            raise HTTPException(status_code=403, detail="Tool actor required")
        await authz.require_can_view(AuthzObject.company(claims.company_id), user_id=claims.user_id)
    elif command.operation != call.name:
        raise HTTPException(status_code=403, detail="Operation mismatch")
    if owner == "flows":
        if command.operation not in {"flows.tool", "flows.apply"} or not call.name.startswith("tools."):
            raise HTTPException(status_code=403, detail="Invalid graph operation")
    return command


@dataclass(frozen=True)
class OperationResult:
    result: JsonValue
    platform_effects: list[PlatformEffectEnvelope]


CapabilityHandler = Callable[[CapabilityCallRequest], Awaitable[JsonValue | OperationResult]]

class Operations:
    def __init__(self, redis_client: RedisClient) -> None:
        self._handlers: dict[str, CapabilityHandler] = {}
        self._redis_client: RedisClient = redis_client

    async def invoke(self, request: CapabilityCallRequest) -> CapabilityCallResponse:
        handler = self._handlers.get(request.name)
        if handler is None:
            raise HTTPException(status_code=404, detail="Unknown platform action")
        return await invoke_operation(request, self._redis_client, handler)


async def invoke_operation(
    request: CapabilityCallRequest, redis: RedisClient, handler: CapabilityHandler,
) -> CapabilityCallResponse:
    claims = verify_execution_context(request.context)
    if request.args:
        raise HTTPException(status_code=422, detail="Expected named arguments")
    await TaskCancellation(claims.company_id, claims.task_id, redis).check(user_id=claims.user_id)
    exec_ctx = request.context
    trace_ctx = get_tracer().create_trace_context(
        user_id=exec_ctx.user_id,
        session_agent=exec_ctx.session_id,
        task_id=exec_ctx.task_id,
        context_id=exec_ctx.context_id,
        flow_id=exec_ctx.flow_id,
        branch_id=exec_ctx.branch_id,
        channel=exec_ctx.channel,
    )
    ambient_token = set_current_trace_context(trace_ctx.to_dict())
    try:
        async with traced_operation(
            "platform.capability.call",
            event_type="capability.call",
            operation_category="capability",
            resource_type="flow",
            resource_id=exec_ctx.flow_id,
            trace_ctx=trace_ctx,
            extra_attributes={
                tracing_attr.ATTR_CAPABILITY_NAME: request.name,
                "platform.flow.branch_id": exec_ctx.branch_id,
                "platform.flow.session_id": exec_ctx.session_id,
                "platform.flow.task_id": exec_ctx.task_id,
                "platform.flow.context_id": exec_ctx.context_id,
            },
        ):
            capability_result = await handler(request)
    except ServiceClientError as exc:
        if exc.status_code is not None and 400 <= exc.status_code < 500:
            raise HTTPException(status_code=exc.status_code, detail=exc.http_detail()) from exc
        raise PlatformUnavailableError("Capability service unavailable") from exc
    except TimeoutError as exc:
        raise HTTPException(status_code=504, detail="Capability execution timed out") from exc
    except MailError as exc:
        raise_http_for_mail_error(exc)
    except CodegenAttemptsExhausted as exc:
        raise WsCommandError(
            "ws_invalid_payload", str(exc), error_code="attempts_exceeded",
            error_params={"attempts": exc.attempts, "language": exc.language},
        ) from exc
    except InvalidOperationArguments as exc:
        raise WsCommandError("ws_invalid_payload", str(exc), error_code=exc.error_code) from exc
    except ValidationError as exc:
        raise HTTPException(
            status_code=422, detail=exc.errors(include_input=False, include_url=False, include_context=False),
        ) from exc
    finally:
        reset_current_trace_context(ambient_token)
    if isinstance(capability_result, OperationResult):
        return CapabilityCallResponse(
            status="ok", result=capability_result.result, state=request.state,
            platform_effects=capability_result.platform_effects,
        )
    return CapabilityCallResponse(status="ok", result=capability_result, state=request.state)


def optional_string(value: JsonValue, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError(f"{name} must be string")
    stripped = value.strip()
    return stripped if stripped else None


def required_string(value: JsonValue, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise TypeError(f"{name} must be non-empty string")
    return value.strip()


def optional_int(value: JsonValue, name: str) -> int | None:
    if value is None:
        return None
    if not isinstance(value, int):
        raise TypeError(f"{name} must be integer")
    return value


def optional_object(value: JsonValue, name: str) -> JsonObject | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        raise TypeError(f"{name} must be object")
    return dict(value)


def optional_array(value: JsonValue, name: str) -> list[JsonValue] | None:
    if value is None:
        return None
    if not isinstance(value, list):
        raise TypeError(f"{name} must be array")
    return list(value)
