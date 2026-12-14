"""Локальный прогон через публичный HTTP-вход Sandbox тестового стека."""

from __future__ import annotations

import argparse
import asyncio
import json
import time
import uuid
from collections import Counter

from httpx2 import AsyncClient

from core.capabilities import (
    CAPABILITY_LANGUAGES,
    CapabilityExecutionContext,
    CapabilityExecutionTokenClaims,
    CapabilityLanguage,
    CapabilityManifest,
    CodeExecutionRequest,
    execution_token_exp,
    issue_execution_token,
    locked_down_code_sandbox_policy,
)
from core.capabilities.models import SANDBOX_EXEC_PATH, CodeExecutionResponse
from scripts.testing.load_metrics import elapsed, timings
from scripts.testing.stack import bootstrap_test_environment

_PROGRAMS: tuple[tuple[CapabilityLanguage, str], ...] = (
    ("python", """async def run(args, state):
    state['x'] = args['x'] + 1
    return {'ok': state['x']}
"""),
    ("javascript", """async function run(args, state) {
  state.x = args.x + 1;
  return {ok: state.x};
}
"""),
    ("typescript", """async function run(args: {x: number}, state: Record<string, unknown>) {
  state.x = args.x + 1;
  return {ok: state.x};
}
"""),
    ("go", """package main

func Run(args map[string]any, state map[string]any) (any, error) {
    state["x"] = args["x"].(float64) + 1
    return map[string]any{"ok": state["x"]}, nil
}
"""),
    ("csharp", """using System.Collections.Generic;
using System.Threading.Tasks;

Task<object?> Run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    state["x"] = System.Convert.ToInt64(args["x"]) + 1;
    return Task.FromResult<object?>(new Dictionary<string, object?> { ["ok"] = state["x"] });
}
"""),
)


def request(language: CapabilityLanguage, code: str, index: int) -> CodeExecutionRequest:
    key = uuid.uuid4().hex
    claims = CapabilityExecutionTokenClaims(
        company_id="system", user_id=f"probe-{key}", flow_id=f"load-{key}",
        branch_id="main", session_id=f"load-{key}:{key}", task_id=key, context_id=key,
        channel="a2a", request_id=key, exp=execution_token_exp(120),
    )
    return CodeExecutionRequest(
        kind="node", language=language, code=code, args={"x": index}, state={},
        wall_time_limit_seconds=30,
        sandbox=locked_down_code_sandbox_policy(
            wall_time_limit_seconds=30, cpu_time_limit_seconds=30, memory_limit_mb=256,
            filesystem_limit_mb=64, stdout_stderr_limit_bytes=1_048_576,
        ),
        context=CapabilityExecutionContext(
            execution_token=issue_execution_token(claims), company_id=claims.company_id,
            user_id=claims.user_id, flow_id=claims.flow_id, branch_id=claims.branch_id,
            session_id=claims.session_id, task_id=claims.task_id, context_id=claims.context_id,
            channel=claims.channel, request_id=key, trace_id=key,
        ),
        capability_manifest=CapabilityManifest(version="load", capabilities=[]),
    )


async def run(client: AsyncClient, body: CodeExecutionRequest, expected: int) -> str:
    if not body.context.request_id or not body.context.trace_id:
        raise ValueError("missing execution identity")
    response = await client.post(
        SANDBOX_EXEC_PATH, json=body.model_dump(mode="json"),
        headers={"X-Request-Id": body.context.request_id, "X-Trace-Id": body.context.trace_id},
    )
    if response.status_code != 200:
        return f"http_{response.status_code}"
    execution = CodeExecutionResponse.model_validate_json(response.content)
    if execution.error is not None:
        return f"{execution.error.stage}.{execution.error.exception_type}"
    if execution.status != "completed":
        return execution.status
    if execution.result != {"ok": expected} or execution.state != {"x": expected}:
        return "invalid_output"
    return "completed"


async def series(
    client: AsyncClient, *, count: int, parallel: int,
    programs: tuple[tuple[CapabilityLanguage, str], ...],
) -> bool:
    work = iter(range(count))
    rows: list[tuple[CapabilityLanguage, str, float]] = []
    start = time.monotonic()

    async def consume() -> None:
        for index in work:
            language, code = programs[index % len(programs)]
            body = request(language, code, index)
            begin = time.monotonic()
            try:
                async with asyncio.timeout(40):
                    status = await run(client, body, index + 1)
            except Exception as exc:
                status = type(exc).__name__
            duration = elapsed(begin)
            rows.append((language, status, duration))
            print(json.dumps({
                "parallel": parallel, "index": index, "language": language,
                "status": status, "duration_ms": duration,
            }), flush=True)

    async with asyncio.TaskGroup() as group:
        for _ in range(parallel):
            _ = group.create_task(consume())
    elapsed_ms = elapsed(start)
    completed = sum(status == "completed" for _, status, _ in rows)
    print(json.dumps({
        "summary": True, "parallel": parallel, "count": count, "elapsed_ms": elapsed_ms,
        "success_per_second": round(completed * 1000 / elapsed_ms, 3),
        "status": Counter(status for _, status, _ in rows),
        "all_ms": timings([duration for _, _, duration in rows]),
        "languages": {
            name: {
                "status": Counter(status for lang, status, _ in rows if lang == name),
                "all_ms": timings([duration for lang, _, duration in rows if lang == name]),
            } for name, _ in programs
        },
    }), flush=True)
    return completed == count


class _Args(argparse.Namespace):
    count: int = 0
    clients: list[int] = []
    language: CapabilityLanguage | None = None


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("--count", type=int, required=True)
    _ = parser.add_argument("--clients", type=int, nargs="+", required=True)
    _ = parser.add_argument("--language", choices=CAPABILITY_LANGUAGES)
    args = parser.parse_args(namespace=_Args())
    bootstrap_test_environment()
    programs = tuple(p for p in _PROGRAMS if args.language is None or args.language == p[0])
    if not programs or args.count < len(programs) or not all(
        1 <= size <= min(args.count, 64) for size in args.clients
    ):
        parser.error("invalid count or concurrency")
    ok = True
    async with AsyncClient(base_url="http://127.0.0.1:9029", timeout=35, trust_env=False) as client:
        for size in args.clients:
            passed = await series(client, count=args.count, parallel=size, programs=programs)
            ok = ok and passed
    if not ok:
        raise SystemExit(1)


if __name__ == "__main__":
    asyncio.run(main())
