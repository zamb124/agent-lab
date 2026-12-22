from __future__ import annotations

import json
from textwrap import indent
from uuid import uuid4

from core.capabilities import (
    CapabilityCallRequest,
    CapabilityExecutionContext,
    CapabilityExecutionTokenClaims,
    execution_token_exp,
)
from core.types import JsonObject, JsonValue
from tests.sandbox.publication import context_from_claims


def meeting_window() -> JsonObject:
    return {"start_at": "2026-03-01T00:00:00Z", "end_at": "2026-03-02T00:00:00Z", "limit": 1}


def assert_meeting_schedule(schedule: object) -> None:
    assert isinstance(schedule, dict)
    assert schedule["source"] == "sync" and schedule["complete_calendar"] is False
    assert isinstance(schedule["limit_reached"], bool)
    items = schedule["items"]
    assert isinstance(items, list) and len(items) <= 1
    for meeting in items:
        assert isinstance(meeting, dict)
        assert set(meeting) == {"start_at", "end_at", "status", "all_day"}


def execution_claims(
    *,
    user_id: str,
    allowed_capabilities: list[str] | None = None,
    namespace: str | None = None,
    max_calls: int = 0,
) -> CapabilityExecutionTokenClaims:
    key = uuid4().hex
    flow_id = f"capability-{key}"
    return CapabilityExecutionTokenClaims(
        company_id="system", user_id=user_id, flow_id=flow_id, branch_id="main",
        session_id=f"{flow_id}:{key}", task_id=key, context_id=key,
        namespace=namespace, max_calls=max_calls, allowed_capabilities=allowed_capabilities or [],
        channel="test" if namespace is not None else "a2a",
        exp=execution_token_exp(120 if namespace is not None else 300),
    )


def namespace_execution(
    *, namespace: str, grants: list[str] | None = None, max_calls: int = 0,
) -> CapabilityExecutionContext:
    return context_from_claims(execution_claims(
        user_id="system", namespace=namespace, allowed_capabilities=grants, max_calls=max_calls,
    ))


def signed_context(
    *,
    user_id: str,
    allowed_capabilities: list[str] | None = None,
) -> CapabilityExecutionContext:
    return context_from_claims(execution_claims(user_id=user_id, allowed_capabilities=allowed_capabilities))


def capability_request(
    name: str,
    kwargs: JsonObject,
    *,
    user_id: str,
    allowed_capabilities: list[str] | None = None,
    args: list[JsonValue] | None = None,
) -> CapabilityCallRequest:
    return CapabilityCallRequest(
        context=signed_context(
            user_id=user_id, allowed_capabilities=allowed_capabilities
        ),
        name=name,
        kwargs=kwargs,
        args=args or [],
    )


def python_codegen_responses(first: str, *following: str) -> list[JsonObject]:
    """One Python function body per generation, in the order consumed by MockLLM."""
    return [
        {"type": "text", "content": json.dumps({"code": "async def run(args, state):\n" + indent(body, "    ")})}
        for body in (first, *following)
    ]


def codegen_request(
    user_id: str,
    task: str,
    *,
    attempts: int,
    run_args: JsonObject | None = None,
    allowed_capabilities: list[str] | None = None,
) -> CapabilityCallRequest:
    kwargs: JsonObject = {
        "task": task, "language": "python", "entrypoint": "run", "state": {},
        "max_iterations": attempts, "wall_time_limit_seconds": 30,
    }
    if run_args is not None:
        kwargs["run_args"] = run_args
    return capability_request("sandbox.codegen", kwargs, user_id=user_id, allowed_capabilities=allowed_capabilities)
