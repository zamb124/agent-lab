"""Публикация SDK через штатный HTTP-контракт тестового стека."""

from base64 import b64encode
from dataclasses import KW_ONLY, dataclass

from httpx2 import AsyncClient

from core.capabilities import (
    CapabilityExecutionContext,
    CapabilityExecutionTokenClaims,
    CapabilityLanguage,
    CodeExecutionRequest,
    CodeExecutionResponse,
    CodeSandboxPolicy,
    CodeValidationRequest,
    CodeValidationResponse,
    execution_token_exp,
    issue_execution_token,
)
from core.capabilities.models import (
    SANDBOX_VALIDATE_PATH,
    CapabilityManifest,
    function_sandbox_policy,
)
from core.clients.sandbox_client import SandboxClient
from core.config import get_settings
from core.context.context import require_active_company
from core.sandbox.guest.models import GuestInvokeKind, GuestLanguage, GuestRebuildRequest
from core.sandbox.guest.providers.toml import parse_sandbox_toml
from core.types import JsonObject


@dataclass(frozen=True, slots=True)
class SandboxActor:
    """Sign each independent validation or execution at dispatch, never cache credentials."""

    system_user_id: str
    unique_id: str
    allowed: tuple[str, ...] = ()
    _: KW_ONLY
    company_id: str | None = None
    tool_call_id: str | None = None
    session_key: str | None = None
    namespace: str | None = None
    request_id: str | None = None
    trace_id: str | None = None

    @property
    def correlation_headers(self) -> dict[str, str]:
        if not self.request_id or not self.trace_id:
            raise ValueError("Both request_id and trace_id are required for correlation")
        return {"X-Request-Id": self.request_id, "X-Trace-Id": self.trace_id}

    def context(self) -> CapabilityExecutionContext:
        return self.signed()[1]

    def signed(self) -> tuple[CapabilityExecutionTokenClaims, CapabilityExecutionContext]:
        flow_id = self.session_key or self.unique_id
        claims = CapabilityExecutionTokenClaims(
            company_id=self.company_id if self.company_id is not None else require_active_company().company_id,
            user_id=self.system_user_id,
            namespace=self.namespace,
            request_id=self.request_id,
            source_node_id=self.unique_id,
            source_tool_call_id=self.tool_call_id,
            durable_execution_branch_id=self.unique_id if self.tool_call_id else None,
            durable_node_schedule_sequence=1 if self.tool_call_id else None,
            durable_superstep_sequence=0 if self.tool_call_id else None,
            flow_id=flow_id,
            branch_id="main",
            session_id=f"{flow_id}:{flow_id}" if self.tool_call_id else self.unique_id,
            task_id=self.unique_id,
            context_id=flow_id,
            channel="a2a",
            exp=execution_token_exp(240),
            allowed_capabilities=list(self.allowed),
        )
        return claims, context_from_claims(claims, trace_id=self.trace_id)


@dataclass(frozen=True, slots=True)
class SandboxSdk:
    client: SandboxClient
    manifest: CapabilityManifest

    def source(
        self, language: CapabilityLanguage, code: str, actor: SandboxActor, *,
        debug: bool = False, entrypoint: str | None = None, policy: CodeSandboxPolicy | None = None,
    ) -> CodeValidationRequest:
        sandbox = policy or function_sandbox_policy(90)
        return CodeValidationRequest(
            kind="node", language=language, code=code, context=actor.context(),
            debug=debug, entrypoint=entrypoint, capability_manifest=self.manifest,
            wall_time_limit_seconds=sandbox.limits.wall_time_limit_seconds, sandbox=sandbox,
        )

    async def publish(
        self, language: CapabilityLanguage, code: str, actor: SandboxActor, *,
        debug: bool = False, entrypoint: str | None = None, policy: CodeSandboxPolicy | None = None, timeout: int = 245,
    ) -> CodeValidationResponse:
        request = self.source(language, code, actor, debug=debug, entrypoint=entrypoint, policy=policy)
        result = await self.client.validate(request, timeout=timeout)
        assert result.valid and result.program_id, result.error
        return result

    async def run(
        self, language: CapabilityLanguage, code: str, *, actor: SandboxActor,
        args: JsonObject | None = None, state: JsonObject | None = None, entrypoint: str | None = None,
        policy: CodeSandboxPolicy | None = None, timeout: float = 120,
    ) -> CodeExecutionResponse:
        """Use a fresh execution grant after the potentially long build."""
        sandbox = policy or function_sandbox_policy(60)
        publication = await self.publish(language, code, actor, entrypoint=entrypoint, policy=sandbox, timeout=250)
        request = publication.invocation(
            args=args or {}, state=state or {}, context=actor.context(), timeout_seconds=sandbox.limits.wall_time_limit_seconds,
        )
        return await self.client.execute(request, timeout=timeout)


def context_from_claims(
    claims: CapabilityExecutionTokenClaims, *, trace_id: str | None = None,
) -> CapabilityExecutionContext:
    """Use the exact execution identity supplied by the caller."""
    return CapabilityExecutionContext(
        execution_token=issue_execution_token(claims),
        company_id=claims.company_id,
        namespace=claims.namespace,
        request_id=claims.request_id,
        trace_id=trace_id,
        user_id=claims.user_id,
        source_node_id=claims.source_node_id,
        source_tool_call_id=claims.source_tool_call_id,
        durable_execution_branch_id=claims.durable_execution_branch_id,
        durable_node_schedule_sequence=claims.durable_node_schedule_sequence,
        durable_superstep_sequence=claims.durable_superstep_sequence,
        flow_id=claims.flow_id,
        branch_id=claims.branch_id,
        session_id=claims.session_id,
        task_id=claims.task_id,
        context_id=claims.context_id,
        channel=claims.channel,
    )


async def validate_function(source: CodeValidationRequest) -> CodeValidationResponse:
    url = get_settings().server.get_service_url("sandbox")
    async with AsyncClient(base_url=url, timeout=250, trust_env=False) as client:
        response = await client.post(SANDBOX_VALIDATE_PATH, json=source.model_dump(mode="json"))
    _ = response.raise_for_status()
    return CodeValidationResponse.model_validate_json(response.content)


async def publish_function(
    source: CodeValidationRequest,
    *,
    args: JsonObject,
    state: JsonObject,
    actor: SandboxActor | None = None,
) -> CodeExecutionRequest:
    publication = await validate_function(source)
    assert publication.valid, publication.error
    return publication.invocation(
        args=args,
        state=state,
        context=source.context if actor is None else actor.context(),
        timeout_seconds=source.wall_time_limit_seconds,
    )


def guest_project(
    files: dict[str, bytes], user_id: str, key: str, language: str = "python"
) -> GuestRebuildRequest:
    invoke = parse_sandbox_toml(files["sandbox.toml"]).invoke
    assert invoke.kind and invoke.argv
    return GuestRebuildRequest(
        branch_id="main",
        flow_id=key,
        node_id=key,
        company_id=require_active_company().company_id,
        user_id=user_id,
        catalog_id=key,
        language=GuestLanguage(language),
        invoke_kind=GuestInvokeKind(invoke.kind),
        invoke_argv=invoke.argv,
        invoke_listen_port=invoke.listen_port,
        files={name: b64encode(raw).decode() for name, raw in files.items()},
    )
