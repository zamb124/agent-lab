"""Строгие тесты контракта безопасности sandbox."""

from __future__ import annotations

import pytest
from httpx2 import AsyncClient

from core.capabilities import (
    CapabilityExecutionContext,
    CapabilityExecutionTokenClaims,
    CapabilityLanguage,
    CapabilityManifest,
    CodeSandboxFilesystemPolicy,
    CodeSandboxNetworkPolicy,
    CodeSandboxPolicy,
    CodeSandboxResourceLimits,
    CodeValidationRequest,
    execution_token_exp,
    issue_execution_token,
    locked_down_code_sandbox_policy,
)
from core.middleware.auth.route_config import RouteMatcher
from tests.sandbox.publication import publish_function

pytestmark = pytest.mark.timeout(180)


@pytest.mark.parametrize("owner", ["flows", "frontend", "office", "search", "worktracker"])
def test_owner_routes_accept_internal_operation_tickets(owner: str) -> None:
    rule = RouteMatcher().match(f"/{owner}/api/internal/capabilities")
    assert rule is not None and rule.context_type == "anonymous" and not rule.auth_required


def _sandbox_policy(wall_time_limit_seconds: int) -> CodeSandboxPolicy:
    return locked_down_code_sandbox_policy(
        wall_time_limit_seconds=wall_time_limit_seconds,
        cpu_time_limit_seconds=wall_time_limit_seconds,
        memory_limit_mb=256,
        filesystem_limit_mb=64,
        stdout_stderr_limit_bytes=1_048_576,
    )


def _execution_context(execution_token: str) -> CapabilityExecutionContext:
    return CapabilityExecutionContext(
        execution_token=execution_token,
        company_id="system",
        user_id="test_user",
        flow_id="security_test_flow",
        branch_id="main",
        session_id="security_test_flow:security_context",
        task_id="security_task",
        context_id="security_context",
        channel="a2a",
        request_id="security-request-id",
        trace_id="security-trace-id",
    )


def _signed_context() -> CapabilityExecutionContext:
    claims = CapabilityExecutionTokenClaims(
        company_id="system",
        user_id="test_user",
        flow_id="security_test_flow",
        branch_id="main",
        session_id="security_test_flow:security_context",
        task_id="security_task",
        context_id="security_context",
        channel="a2a",
        request_id="security-request-id",
        restrict_capabilities=True,
        exp=execution_token_exp(300),
    )
    return _execution_context(issue_execution_token(claims))


async def _execution_request(language: CapabilityLanguage, code: str) -> dict[str, object]:
    wall_time_limit_seconds = 30
    source = CodeValidationRequest(
        kind="node",
        language=language,
        code=code,
        entrypoint=None,
        wall_time_limit_seconds=wall_time_limit_seconds,
        sandbox=_sandbox_policy(wall_time_limit_seconds),
        context=_signed_context(),
        capability_manifest=CapabilityManifest(version="security-test", capabilities=[]),
    )
    request = await publish_function(source, args={}, state={})
    return request.model_dump(mode="json")


def _validation_request(language: CapabilityLanguage, code: str) -> dict[str, object]:
    wall_time_limit_seconds = 30
    request = CodeValidationRequest(
        kind="node",
        language=language,
        code=code,
        entrypoint=None,
        wall_time_limit_seconds=wall_time_limit_seconds,
        sandbox=_sandbox_policy(wall_time_limit_seconds),
        context=_signed_context(),
        capability_manifest=CapabilityManifest(version="security-test", capabilities=[]),
    )
    return request.model_dump(mode="json")


def test_sandbox_policy_rejects_dynamic_code() -> None:
    with pytest.raises(ValueError, match="allow_dynamic_code"):
        CodeSandboxPolicy(
            profile="locked_down_v1",
            limits=CodeSandboxResourceLimits(
                wall_time_limit_seconds=30,
                cpu_time_limit_seconds=30,
                memory_limit_mb=256,
                filesystem_limit_mb=64,
                stdout_stderr_limit_bytes=1_048_576,
            ),
            network=CodeSandboxNetworkPolicy(
                mode="capabilities_only",
                allowed_services=["sandbox"],
            ),
            filesystem=CodeSandboxFilesystemPolicy(
                mode="ephemeral_workspace",
                read_only_root=True,
                writable_tmp=True,
            ),
            allow_dynamic_code=True,
            allow_reflection=False,
        )


def test_validation_request_requires_sandbox_wall_time_match() -> None:
    with pytest.raises(ValueError, match="wall_time_limit_seconds"):
        CodeValidationRequest(
            kind="node",
            language="python",
            code="async def run(args, state):\n    return None\n",
            entrypoint=None,
            wall_time_limit_seconds=10,
            sandbox=_sandbox_policy(30),
            context=_signed_context(),
            capability_manifest=CapabilityManifest(version="security-test", capabilities=[]),
        )


@pytest.mark.asyncio
async def test_python_runner_rejects_invalid_execution_token(sandbox_services) -> None:
    payload = await _execution_request(
        "python",
        "async def run(args, state):\n"
        "    state['executed'] = True\n"
        "    return {'ok': True}\n",
    )
    context = payload["context"]
    assert isinstance(context, dict)
    context["execution_token"] = "invalid.token"

    async with AsyncClient(timeout=30.0) as client:
        response = await client.post(
            f"{sandbox_services['sandbox']}/sandbox/api/v1/exec",
            json=payload,
            headers={"X-Request-Id": "security-request-id", "X-Trace-Id": "security-trace-id"},
        )
    response.raise_for_status()
    body = response.json()
    assert body["status"] == "failed"
    assert body["error"]["stage"] == "security"
    assert body["error"]["request_id"] == "security-request-id"
    assert body["error"]["trace_id"] == "security-trace-id"


@pytest.mark.asyncio
@pytest.mark.parametrize(("code", "denied"), [
    ("async def run(args, state):\n    return eval('1 + 1')\n", "eval"),
    ("import os\n\nasync def run(args, state):\n    return os.environ\n", "os"),
])
async def test_publication_rejects_disallowed_python(sandbox_client, code, denied) -> None:
    source = CodeValidationRequest.model_validate(_validation_request("python", code))
    response = await sandbox_client.validate(source, timeout=30)
    assert not response.valid and response.program_id is None
    assert response.error and response.error.stage == "security"
    assert response.error.exception_type == "SandboxPolicyViolation"
    assert denied in response.error.message


@pytest.mark.asyncio
async def test_python_runner_rejects_direct_call_outside_signed_grant(
    sandbox_services,
) -> None:
    payload = await _execution_request(
        "python",
        "async def run(args, state):\n"
        "    return await capability('files.create', content='x', original_name='x.txt')\n",
    )

    async with AsyncClient(timeout=30.0) as client:
        response = await client.post(
            f"{sandbox_services['sandbox']}/sandbox/api/v1/exec",
            json=payload,
            headers={"X-Request-Id": "security-request-id", "X-Trace-Id": "security-trace-id"},
        )
    response.raise_for_status()
    body = response.json()
    assert body["status"] == "failed"
    assert body["error"]["stage"] == "security"
    assert "Capability not allowed" in body["error"]["message"]
    assert body["error"]["exception_type"] == "PermissionError"
