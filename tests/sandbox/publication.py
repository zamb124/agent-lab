"""Публикация SDK через штатный HTTP-контракт тестового стека."""

from httpx2 import AsyncClient

from core.capabilities import (
    CapabilityExecutionContext,
    CapabilityExecutionTokenClaims,
    CodeExecutionRequest,
    CodeValidationRequest,
    CodeValidationResponse,
    execution_token_exp,
    issue_execution_token,
)
from core.capabilities.models import SANDBOX_VALIDATE_PATH
from core.config import get_settings
from core.context.context import require_active_company
from core.types import JsonObject


def signed_invocation(
    system_user_id: str,
    unique_id: str,
    allowed: list[str],
    *,
    company_id: str | None = None,
    tool_call_id: str | None = None,
    session_key: str | None = None,
    namespace: str | None = None,
) -> tuple[CapabilityExecutionTokenClaims, CapabilityExecutionContext]:
    flow_id = session_key or unique_id
    claims = CapabilityExecutionTokenClaims(
        company_id=company_id if company_id is not None else require_active_company().company_id,
        user_id=system_user_id,
        namespace=namespace,
        source_node_id=unique_id,
        source_tool_call_id=tool_call_id,
        durable_execution_branch_id=unique_id if tool_call_id else None,
        durable_node_schedule_sequence=1 if tool_call_id else None,
        durable_superstep_sequence=0 if tool_call_id else None,
        flow_id=flow_id,
        branch_id="main",
        session_id=f"{flow_id}:{flow_id}" if tool_call_id else unique_id,
        task_id=unique_id,
        context_id=flow_id,
        channel="a2a",
        exp=execution_token_exp(240),
        allowed_capabilities=allowed,
    )
    context = CapabilityExecutionContext(
        execution_token=issue_execution_token(claims),
        company_id=claims.company_id,
        namespace=claims.namespace,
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
    return claims, context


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
) -> CodeExecutionRequest:
    publication = await validate_function(source)
    assert publication.valid, publication.error
    return publication.invocation(
        args=args,
        state=state,
        context=source.context,
        timeout_seconds=source.wall_time_limit_seconds,
    )
