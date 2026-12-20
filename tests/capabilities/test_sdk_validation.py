"""Контракт допуска к исполнению и проверки SDK."""

from __future__ import annotations

import pytest

from core.capabilities import (
    CAPABILITY_LANGUAGES,
    CapabilityExecutionContext,
    CapabilityExecutionTokenClaims,
    CapabilityLanguage,
    CapabilityManifest,
    CodeExecutionRequest,
    CodeSandboxPolicy,
    CodeValidationRequest,
    execution_token_exp,
    issue_execution_token,
    locked_down_code_sandbox_policy,
)
from core.clients.sandbox_client import SandboxClient


def _sandbox_policy(wall_time_limit_seconds: int) -> CodeSandboxPolicy:
    return locked_down_code_sandbox_policy(
        wall_time_limit_seconds=wall_time_limit_seconds,
        cpu_time_limit_seconds=wall_time_limit_seconds,
        memory_limit_mb=256,
        filesystem_limit_mb=64,
        stdout_stderr_limit_bytes=1_048_576,
    )


def _claims() -> CapabilityExecutionTokenClaims:
    return CapabilityExecutionTokenClaims(
        company_id="system",
        user_id="executor_unit_user",
        flow_id="executor_unit_flow",
        branch_id="main",
        session_id="executor_unit_flow:executor_unit_ctx",
        task_id="executor_unit_task",
        context_id="executor_unit_ctx",
        channel="a2a",
        request_id="executor-unit-request-id",
        exp=execution_token_exp(300),
    )


def _signed_context() -> CapabilityExecutionContext:
    return CapabilityExecutionContext(
        execution_token=issue_execution_token(_claims()),
        company_id="system",
        user_id="executor_unit_user",
        flow_id="executor_unit_flow",
        branch_id="main",
        session_id="executor_unit_flow:executor_unit_ctx",
        task_id="executor_unit_task",
        context_id="executor_unit_ctx",
        channel="a2a",
        request_id="executor-unit-request-id",
        trace_id="executor-unit-trace-id",
    )


def _tampered_context() -> CapabilityExecutionContext:
    """Context где company_id не совпадает с claims в token — verify_execution_context падает."""
    return CapabilityExecutionContext(
        execution_token=issue_execution_token(_claims()),
        company_id="attacker-company",
        user_id="executor_unit_user",
        flow_id="executor_unit_flow",
        branch_id="main",
        session_id="executor_unit_flow:executor_unit_ctx",
        task_id="executor_unit_task",
        context_id="executor_unit_ctx",
        channel="a2a",
        request_id="executor-unit-request-id",
        trace_id="executor-unit-trace-id",
    )


def _validation_request(
    language: CapabilityLanguage,
    code: str,
    *,
    context: CapabilityExecutionContext | None = None,
) -> CodeValidationRequest:
    return CodeValidationRequest(
        kind="node",
        language=language,
        code=code,
        entrypoint=None,
        wall_time_limit_seconds=30,
        sandbox=_sandbox_policy(30),
        context=context or _signed_context(),
        capability_manifest=CapabilityManifest(version="unit-test", capabilities=[]),
    )



@pytest.mark.asyncio
async def test_invalid_company_rejected_before_execution(sandbox_client: SandboxClient) -> None:
    request = CodeExecutionRequest(program_id="a" * 64, timeout_seconds=5, context=_tampered_context())
    response = await sandbox_client.execute(request, timeout=30)
    assert response.status == "failed"
    assert response.error is not None
    assert response.error.stage == "security"
    assert response.error.request_id == request.context.request_id
    assert response.error.trace_id == request.context.trace_id


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@pytest.mark.asyncio
async def test_invalid_company_rejected_before_validation(sandbox_client: SandboxClient, language: CapabilityLanguage) -> None:
    request = _validation_request(language, "x", context=_tampered_context())
    response = await sandbox_client.validate(request, timeout=30)
    assert not response.valid
    assert response.error is not None
    assert response.error.stage == "security"
    assert response.program_id is None
