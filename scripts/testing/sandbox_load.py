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
    CodeValidationRequest,
    execution_token_exp,
    issue_execution_token,
    locked_down_code_sandbox_policy,
)
from core.capabilities.models import (
    SANDBOX_EXEC_PATH,
    SANDBOX_VALIDATE_PATH,
    CodeExecutionResponse,
    CodeValidationResponse,
)
from scripts.testing.load_metrics import elapsed, timings
from scripts.testing.sandbox_kata import guest_slots, local_guest_budget
from scripts.testing.stack import TEST_SANDBOX_PORT, bootstrap_test_environment
from scripts.testing.stack_lock import acquire_stack


def programs(*, markers: bool = False) -> tuple[tuple[CapabilityLanguage, str], ...]:
    """Одна контрольная функция для HTTP и прямого назначения на узле."""
    def instrument(source: str, statement: str) -> str:
        def mark(event: str) -> str:
            return statement.format(event) + "\n" if markers else ""

        return source.replace("$enter", mark("enter")).replace("$leave", mark("leave"))

    node_marker = '  await capability("probe.{}");'
    return (
        ("python", instrument("""async def run(args, state):
$enter    state['x'] = args['x'] + 1
$leave    return {'ok': state['x']}
""", '    await capability("probe.{}")')),
        ("javascript", instrument("""async function run(args, state) {
$enter  state.x = args.x + 1;
$leave  return {ok: state.x};
}
""", node_marker)),
        ("typescript", instrument("""async function run(args: {x: number}, state: Record<string, unknown>) {
$enter  state.x = args.x + 1;
$leave  return {ok: state.x};
}
""", node_marker)),
        ("go", instrument("""package main

func Run(args map[string]any, state map[string]any) (any, error) {
$enter    state["x"] = args["x"].(float64) + 1
$leave    return map[string]any{"ok": state["x"]}, nil
}
""", '    if _, err := Capability("probe.{}", nil); err != nil {{ return nil, err }}')),
        ("csharp", instrument("""using System.Collections.Generic;
using System.Threading.Tasks;

Task<object?> Run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
$enter    state["x"] = System.Convert.ToInt64(args["x"]) + 1;
$leave    return Task.FromResult<object?>(new Dictionary<string, object?> { ["ok"] = state["x"] });
}
""", '    Capability("probe.{}", new()).GetAwaiter().GetResult();')),
    )


def request(language: CapabilityLanguage, code: str) -> CodeValidationRequest:
    key = uuid.uuid4().hex
    claims = CapabilityExecutionTokenClaims(
        company_id="system", user_id="system", flow_id=f"load-{key}",
        branch_id="main", session_id=f"load-{key}:{key}", task_id=key, context_id=key,
        channel="a2a", request_id=key, exp=execution_token_exp(300),
    )
    return CodeValidationRequest(
        kind="node", language=language, code=code,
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


async def run(client: AsyncClient, body: CodeValidationRequest, expected: int, program: CodeValidationResponse) -> tuple[str, str | None]:
    if not body.context.request_id or not body.context.trace_id:
        raise ValueError("missing execution identity")
    invocation = program.invocation(args={"x": expected-1}, state={}, context=body.context, timeout_seconds=120)
    response = await client.post(
        SANDBOX_EXEC_PATH, json=invocation.model_dump(mode="json"),
        headers={"X-Request-Id": body.context.request_id, "X-Trace-Id": body.context.trace_id},
    )
    if response.status_code != 200:
        return f"http_{response.status_code}", None
    mode = response.headers.get("x-sandbox-vm")
    execution = CodeExecutionResponse.model_validate_json(response.content)
    if execution.error is not None:
        return f"{execution.error.stage}.{execution.error.exception_type}", mode
    if execution.status != "completed":
        return execution.status, mode
    if execution.result != {"ok": expected} or execution.state != {"x": expected}:
        return "invalid_output", mode
    if mode not in {"hot", "cold"}:
        return "invalid_vm_mode", None
    return "completed", mode


async def series(
    client: AsyncClient, *, count: int, parallel: int,
    programs: tuple[tuple[CapabilityLanguage, str, CodeValidationResponse], ...],
) -> bool:
    work = iter(range(count))
    rows: list[tuple[CapabilityLanguage, str, float, str | None]] = []
    start = time.monotonic()

    async def consume() -> None:
        for index in work:
            language, code, publication = programs[index % len(programs)]
            body = request(language, code)
            begin = time.monotonic()
            try:
                async with asyncio.timeout(125):
                    status, mode = await run(client, body, index + 1, publication)
            except Exception as exc:
                status, mode = type(exc).__name__, None
            duration = elapsed(begin)
            rows.append((language, status, duration, mode))
            print(json.dumps({
                "parallel": parallel, "index": index, "language": language,
                "status": status, "duration_ms": duration, "vm": mode,
            }), flush=True)

    async with asyncio.TaskGroup() as group:
        for _ in range(parallel):
            _ = group.create_task(consume())
    elapsed_ms = elapsed(start)
    completed = sum(status == "completed" for _, status, _, _ in rows)
    print(json.dumps({
        "summary": True, "parallel": parallel, "count": count, "elapsed_ms": elapsed_ms,
        "success_per_second": round(completed * 1000 / elapsed_ms, 3),
        "status": Counter(status for _, status, _, _ in rows),
        "all_ms": timings([duration for _, _, duration, _ in rows]),
        "languages": {
            name: {
                "status": Counter(status for lang, status, _, _ in rows if lang == name),
                "all_ms": timings([duration for lang, _, duration, _ in rows if lang == name]),
                "completed_ms": {
                    mode: timings([ms for lang, status, ms, vm in rows if lang == name and status == "completed" and vm == mode])
                    for mode in ("hot", "cold")
                },
            } for name, _, _ in programs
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
    with acquire_stack():
        bootstrap_test_environment()
        selected = tuple(p for p in programs() if args.language is None or args.language == p[0])
        if not selected or args.count < len(selected) or not all(
            1 <= size <= min(args.count, 64) for size in args.clients
        ):
            parser.error("invalid count or concurrency")
        ok = True
        async with AsyncClient(base_url=f"http://127.0.0.1:{TEST_SANDBOX_PORT}", timeout=250, trust_env=False) as client:
            # Only preparation uses the VM budget. The load series must exercise
            # the requested concurrency, including oversubscription.
            slots = asyncio.Semaphore(guest_slots(local_guest_budget()))

            async def publish(language: CapabilityLanguage, code: str) -> CodeValidationResponse:
                async with slots:
                    start = time.monotonic()
                    source = request(language, code)
                    response = await client.post(SANDBOX_VALIDATE_PATH, json=source.model_dump(mode="json"))
                    response.raise_for_status()
                    publication = CodeValidationResponse.model_validate_json(response.content)
                    if not publication.valid:
                        raise RuntimeError(f"{language} publication failed: {publication.error}")
                    print(json.dumps({"publication": language, "duration_ms": elapsed(start)}), flush=True)
                    return publication

            async with asyncio.TaskGroup() as jobs:
                tasks = [jobs.create_task(publish(language, code)) for language, code in selected]
            prepared = tuple((lang, code, task.result()) for (lang, code), task in zip(selected, tasks, strict=True))
            for size in args.clients:
                passed = await series(client, count=args.count, parallel=size, programs=prepared)
                ok = ok and passed
        if not ok:
            raise SystemExit(1)


if __name__ == "__main__":
    asyncio.run(main())
