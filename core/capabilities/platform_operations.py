"""Операции платформы для SDK через API сервиса."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Literal

from core.ai.runtime import LLMRuntime
from core.capabilities import (
    CapabilityCallRequest,
    CapabilityManifest,
    PlatformEffect,
    PlatformEffectEnvelope,
    PlatformEffectOrigin,
    verify_execution_token,
)
from core.capabilities.cancellation import TaskCancellation
from core.capabilities.catalog import DOMAINS, PlatformDomains
from core.capabilities.codegen import SandboxCodegenCapabilityArgs
from core.capabilities.invoke_helpers import (
    invoke_llm_complete,
    invoke_text_format_markdown,
    invoke_text_summarize,
)
from core.capabilities.operations import (
    CapabilityHandler,
    OperationResult,
    Operations,
    optional_array,
    optional_int,
    optional_object,
    optional_string,
    required_string,
)
from core.capabilities.sandbox_codegen import invoke_sandbox_codegen
from core.capabilities.tokens import execution_identity_digest
from core.clients.redis_client import RedisClient
from core.clients.sandbox_client import SandboxClient
from core.clients.service_client import ServiceClient
from core.config.models import LLMConfig
from core.context import require_active_company
from core.context.capability import capability_context
from core.errors.boundary import PlatformAccessDeniedError
from core.http.client import HttpRequestKwargs
from core.http.ssrf import OutboundSsrfError, request_outbound_http
from core.identity.team_operations import TeamListMembersArgs, TeamResolveUserArgs, team_members
from core.logging import get_logger
from core.text_transforms import TextTransformService
from core.text_transforms.models import FormatTextMarkdownArgs, SummarizeTextArgs
from core.tracing.operation_span import traced_operation
from core.types import (
    JsonObject,
    JsonValue,
    OtelAttributeValue,
    require_json_value,
)
from core.ui_document.document import FlowUISuggestedPrompts
from core.ui_document.protocol import CONVERSATION_SLOT_ID, FlowUINavigate, FlowUIRender

HTTP_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD")
LogLevel = Literal["debug", "info", "warning", "error"]
LOG_LEVELS: tuple[LogLevel, ...] = ("debug", "info", "warning", "error")
logger = get_logger(__name__)


def _write_sandbox_log(level: LogLevel, message: str, fields: JsonObject) -> None:
    if level == "debug":
        logger.debug("sandbox.capability.sandbox_log", message=message, **fields)
        return
    if level == "info":
        logger.info("sandbox.capability.sandbox_log", message=message, **fields)
        return
    if level == "warning":
        logger.warning("sandbox.capability.sandbox_log", message=message, **fields)
        return
    logger.error("sandbox.capability.sandbox_log", message=message, **fields)


def _trace_event_attribute_value(key: str, value: JsonValue) -> OtelAttributeValue:
    if isinstance(value, bool):
        return value
    if isinstance(value, (str, float)):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, list):
        if not value:
            empty_values: list[str] = []
            return empty_values
        if all(isinstance(item, bool) for item in value):
            return [item for item in value if isinstance(item, bool)]
        if all(isinstance(item, str) for item in value):
            return [item for item in value if isinstance(item, str)]
        if all(isinstance(item, int) and not isinstance(item, bool) for item in value):
            return [item for item in value if isinstance(item, int) and not isinstance(item, bool)]
        if all(isinstance(item, float) for item in value):
            return [item for item in value if isinstance(item, float)]
    raise ValueError(f"trace.event attributes.{key} must be an OTel AttributeValue")


def _http_headers(headers: JsonObject) -> dict[str, str]:
    encoded: dict[str, str] = {}
    for key, value in headers.items():
        if not isinstance(value, str | int | float | bool):
            raise TypeError("headers values must be strings, numbers or booleans")
        encoded[key] = str(value)
    return encoded


def _http_query_params(params: JsonObject) -> dict[str, str]:
    encoded: dict[str, str] = {}
    for key, value in params.items():
        if not isinstance(value, str | int | float | bool):
            raise TypeError("params values must be strings, numbers or booleans")
        encoded[key] = str(value)
    return encoded


def _assert_external_platform_path(path: str) -> None:
    if not path.startswith("/"):
        raise ValueError("path must start with /")
    clean_path = path.split("?", 1)[0].split("#", 1)[0]
    segments = [segment for segment in clean_path.split("/") if segment]
    if ".." in segments or "." in segments:
        raise PermissionError("Path traversal segments are forbidden in platform.request")
    if "internal" in segments:
        raise PermissionError("Internal platform endpoints are forbidden in platform.request")



class PlatformOperations(Operations):
    def __init__(
        self,
        *,
        sandbox_client: SandboxClient,
        service_client: ServiceClient,
        domains: PlatformDomains,
        text_transform_service: TextTransformService,
        redis_client: RedisClient,
        llm_runtime: LLMRuntime,
        llm: LLMConfig,
    ) -> None:
        self._sandbox_client: SandboxClient = sandbox_client
        self._service_client: ServiceClient = service_client
        self._text_transform_service: TextTransformService = text_transform_service
        super().__init__(redis_client)
        self._llm_runtime: LLMRuntime = llm_runtime
        self._llm: LLMConfig = llm
        self._handlers: dict[str, CapabilityHandler] = {
            "tools.team_list_members": self._team,
            "tools.team_resolve_user": self._team,
            "http.request": self._http_request,
            "llm.complete": self._llm_complete,
            "text.summarize": self._text_summarize,
            "text.format_markdown": self._text_format_markdown,
            "platform.request": self._platform_request,
            "trace.event": self._trace_event,
            "ui.render": self._ui_render,
            "ui.navigate": self._ui_navigate,
            "channel.send_with_buttons": self._channel_send_with_buttons,
            "sandbox.codegen": self._sandbox_codegen,
        }
        for method in HTTP_METHODS:
            self._handlers[f"http.{method.lower()}"] = self._make_http_method_handler(method)
        for level in LOG_LEVELS:
            self._handlers[f"log.{level}"] = self._make_log_handler(level)
        overlap = self._handlers.keys() & domains.handlers.keys()
        if overlap:
            raise ValueError(f"Duplicate platform operations: {sorted(overlap)}")
        self._handlers.update(domains.handlers)

    async def _team(self, request: CapabilityCallRequest) -> JsonValue:
        async with capability_context(request.context):
            search = None
            if request.name == "tools.team_resolve_user":
                search = TeamResolveUserArgs.model_validate(request.kwargs)
            else:
                _ = TeamListMembersArgs.model_validate(request.kwargs)
            roster = await team_members(require_active_company(), search)
            return [
                member.model_dump(mode="json", include={"user_id", "name", "email", "roles", "is_flow_employee", "flow_id"})
                for member in roster
            ]

    def _make_http_method_handler(self, method: str) -> CapabilityHandler:
        async def _handler(request: CapabilityCallRequest) -> JsonValue:
            forwarded = request.model_copy(
                update={"kwargs": {"method": method, **dict(request.kwargs)}}
            )
            return await self._http_request(forwarded)

        return _handler

    async def _http_request(self, request: CapabilityCallRequest) -> JsonObject:
        method = required_string(request.kwargs.get("method"), "method").upper()
        url = required_string(request.kwargs.get("url"), "url")
        if method not in {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD"}:
            raise ValueError(f"Unsupported HTTP method: {method}")
        headers = optional_object(request.kwargs.get("headers"), "headers") or {}
        params = optional_object(request.kwargs.get("params"), "params") or {}
        json_body = optional_object(request.kwargs.get("json"), "json")
        body = optional_string(request.kwargs.get("body"), "body")
        timeout_seconds = (
            optional_int(request.kwargs.get("timeout_seconds"), "timeout_seconds") or 30
        )
        if timeout_seconds <= 0 or timeout_seconds > 120:
            raise ValueError("timeout_seconds must be between 1 and 120")
        if json_body is not None and body is not None:
            raise ValueError("Pass either json or body, not both")
        try:
            response = await request_outbound_http(
                method,
                url,
                headers=_http_headers(headers),
                params=_http_query_params(params),
                json_body=json_body,
                body=body,
                timeout_seconds=float(timeout_seconds),
                allow_testing_gateway_loopback=True,
            )
        except OutboundSsrfError as exc:
            raise PlatformAccessDeniedError(str(exc)) from exc
        return {
            "status_code": response.status_code,
            "headers": dict(response.headers),
            "body_text": response.text,
        }

    async def _platform_request(self, request: CapabilityCallRequest) -> JsonValue:
        service = required_string(request.kwargs.get("service"), "service")
        method = required_string(request.kwargs.get("method"), "method").upper()
        path = required_string(request.kwargs.get("path"), "path")
        _assert_external_platform_path(path)
        if method not in HTTP_METHODS:
            raise ValueError(f"Unsupported HTTP method: {method}")
        headers = optional_object(request.kwargs.get("headers"), "headers")
        params = optional_object(request.kwargs.get("params"), "params")
        json_body = optional_object(request.kwargs.get("json"), "json")
        body = optional_string(request.kwargs.get("body"), "body")
        timeout_seconds = (
            optional_int(request.kwargs.get("timeout_seconds"), "timeout_seconds") or 30
        )
        if timeout_seconds <= 0 or timeout_seconds > 120:
            raise ValueError("timeout_seconds must be between 1 and 120")
        kwargs: HttpRequestKwargs = {}
        if headers is not None:
            kwargs["headers"] = _http_headers(headers)
        if params is not None:
            kwargs["params"] = _http_query_params(params)
        if json_body is not None:
            kwargs["json"] = json_body
        if body is not None:
            kwargs["content"] = body
        async with capability_context(request.context):
            result = await self._service_client.request(
                service,
                method,
                path,
                timeout=float(timeout_seconds),
                **kwargs,
            )
        return require_json_value(result, "platform.request.response")

    def _make_log_handler(self, level: LogLevel) -> CapabilityHandler:
        async def _handler(request: CapabilityCallRequest) -> JsonValue:
            message = required_string(request.kwargs.get("message"), "message")
            fields = optional_object(request.kwargs.get("fields"), "fields") or {}
            log_fields = {
                **fields,
                "capability_request_id": request.context.request_id,
                "capability_trace_id": request.context.trace_id,
                "capability_flow_id": request.context.flow_id,
                "capability_task_id": request.context.task_id,
            }
            _write_sandbox_log(level, message, log_fields)
            return {"logged": True}

        return _handler

    async def _trace_event(self, request: CapabilityCallRequest) -> JsonObject:
        event_type = required_string(request.kwargs.get("event_type"), "event_type")
        attributes = optional_object(request.kwargs.get("attributes"), "attributes") or {}
        trace_attributes: dict[str, OtelAttributeValue] = {
            "platform.capability.trace.event_type": event_type,
        }
        for key, value in attributes.items():
            trace_attributes[f"platform.capability.attr.{key}"] = _trace_event_attribute_value(
                key, value
            )
        async with traced_operation(
            "sandbox.capability.trace.event",
            event_type=event_type,
            operation_category="developer",
            resource_type="flow",
            resource_id=request.context.flow_id,
            extra_attributes=trace_attributes,
        ):
            return {"recorded": True}

    @staticmethod
    def _issue_platform_effect(
        request: CapabilityCallRequest,
        effect: PlatformEffect,
    ) -> OperationResult:
        effect_id = str(uuid.uuid4())
        call_id = str(uuid.uuid4())
        context = request.context
        causation_id = context.source_tool_call_id or call_id
        envelope = PlatformEffectEnvelope(
            effect_id=effect_id,
            issued_at=datetime.now(UTC),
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
        result: JsonObject = {
            "issued": True,
            "effect_id": effect_id,
            "kind": effect.kind,
            "capability_call_id": call_id,
        }
        return OperationResult(result=result, platform_effects=[envelope])

    async def _ui_render(self, request: CapabilityCallRequest) -> OperationResult:
        return self._issue_platform_effect(
            request,
            FlowUIRender.model_validate(
                {
                    "slot_id": required_string(request.kwargs.get("slot_id"), "slot_id"),
                    "blocks": optional_array(request.kwargs.get("blocks"), "blocks"),
                }
            ),
        )

    async def _ui_navigate(self, request: CapabilityCallRequest) -> OperationResult:
        return self._issue_platform_effect(
            request,
            FlowUINavigate(page_id=required_string(request.kwargs.get("page_id"), "page_id")),
        )

    async def _channel_send_with_buttons(self, request: CapabilityCallRequest) -> OperationResult:
        buttons = optional_array(request.kwargs.get("buttons"), "buttons")
        button_labels: list[str] = []
        if buttons is not None:
            for button in buttons:
                if not isinstance(button, str):
                    raise TypeError("buttons must be array of strings")
                button_labels.append(button)
        if buttons is None:
            raise TypeError("buttons must be array of strings")
        return self._issue_platform_effect(
            request,
            FlowUIRender(
                slot_id=CONVERSATION_SLOT_ID,
                blocks=[
                    FlowUISuggestedPrompts(
                        block_id="suggested-prompts",
                        items=button_labels,
                    )
                ],
            ),
        )

    async def _llm_complete(self, request: CapabilityCallRequest) -> JsonObject:
        prompt = required_string(request.kwargs.get("prompt"), "prompt")
        system = optional_string(request.kwargs.get("system"), "system")
        provider = optional_string(request.kwargs.get("provider"), "provider")
        model = optional_string(request.kwargs.get("model"), "model")
        max_output_tokens = optional_int(
            request.kwargs.get("max_output_tokens"),
            "max_output_tokens",
        )
        async with capability_context(request.context):
            return await invoke_llm_complete(
                self._text_transform_service,
                prompt=prompt,
                system=system,
                provider=provider,
                model=model,
                max_output_tokens=max_output_tokens,
            )

    async def _text_summarize(self, request: CapabilityCallRequest) -> JsonObject:
        args = SummarizeTextArgs.model_validate(request.kwargs)
        async with capability_context(request.context):
            return await invoke_text_summarize(
                self._text_transform_service,
                text=args.text,
                instruction=args.instruction,
                provider=args.provider,
                model=args.model,
                max_output_tokens=args.max_output_tokens,
            )

    async def _text_format_markdown(self, request: CapabilityCallRequest) -> JsonObject:
        args = FormatTextMarkdownArgs.model_validate(request.kwargs)
        async with capability_context(request.context):
            return await invoke_text_format_markdown(self._text_transform_service, text=args.text)

    async def _sandbox_codegen(self, request: CapabilityCallRequest) -> JsonObject:
        args = SandboxCodegenCapabilityArgs.model_validate(request.kwargs)
        async with capability_context(request.context):
            docs = ""
            manifest = CapabilityManifest(version="capabilities.v1")
            if args.task is not None or args.uses:
                claims = verify_execution_token(request.context.execution_token)
                # An empty grant allows generated code to call no capabilities.
                allowed = frozenset(claims.allowed_capabilities)
                if args.uses:
                    reads = {
                        op.definition.name for domain in DOMAINS if not domain.tool_only
                        for op in domain if op.connected and op.codegen
                    }
                    allowed = allowed.intersection(reads, args.uses)
                snapshot = await self._sandbox_client.codegen_snapshot(args.language, allowed)
                manifest = snapshot.manifest
                if args.uses and set(args.uses) != snapshot.methods.keys():
                    raise PlatformAccessDeniedError("Requested reads unavailable for this execution")
                if args.task is not None:
                    docs = snapshot.documentation(task=args.task, limit=args.max_doc_chars)
            return await invoke_sandbox_codegen(
                request, args=args, llm_runtime=self._llm_runtime, llm=self._llm,
                sandbox_client=self._sandbox_client, manifest=manifest, docs=docs,
                cancellation=TaskCancellation(request.context.company_id, request.context.task_id, self._redis_client),
            )
