"""MegaFlow harness: codegen mega-graph + A2A driver с auto-resume + метрики.

Вертикальный срез end-to-end pipeline. Полнота покрытия — отдельная метрика
(matrix compiler), здесь — исполнение и измерение.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any

from httpx2 import AsyncClient

from core.clients.a2a_client import A2AClient
from tests.megaflow.compiler import linear_code_graph

# ---------------------------------------------------------------------------
# Codegen: python mega-flow graph
# ---------------------------------------------------------------------------

def python_batch_node_code(calls: list[tuple[str, dict[str, Any]]], *, tag: str) -> str:
    """Код batch-ноды: последовательные вызовы capabilities, результаты в state.

    Каждый вызов обёрнут в per-call error capture: failure одной capability
    не маскируется успехом ноды — oracle читает per-call records.
    """
    lines = [
        "async def run(args, state):",
        "    records = {}",
    ]
    for idx, (name, kwargs) in enumerate(calls):
        ns, method = name.split(".", 1)
        key = f"{tag}_{idx}"
        args_src = ", ".join(f"{k}={v!r}" for k, v in kwargs.items())
        lines.append("    try:")
        lines.append(f"        _r = await {ns}.{method}({args_src})")
        lines.append(f"        records[{key!r}] = {{'ok': True, 'result_type': type(_r).__name__}}")
        lines.append("    except Exception as _e:")
        lines.append(f"        records[{key!r}] = {{'ok': False, 'error': str(_e)[:300], 'capability': {name!r}}}")
    lines.append("    return {'records': records}")
    return "\n".join(lines)


def python_hitl_node_code(*, question: str, task_title: str, queue_slug: str, tag: str) -> str:
    """Replay-safe HITL: линейный код, tool возвращает ответ оператора при resume."""
    return (
        "async def run(args, state):\n"
        f"    answer = await tools.hitl_operator_task(question={question!r}, "
        f"task_title={task_title!r}, assignee_queue={queue_slug!r})\n"
        f"    return {{'hitl_answer_{tag}': answer}}\n"
    )


def python_ask_user_node_code(*, question: str, tag: str) -> str:
    """ask_user с checkpoint-идиомой: первая генерация interrupt, resume — ответ в content."""
    return (
        "async def run(args, state):\n"
        f"    if state.get('asked_{tag}'):\n"
        f"        return {{'user_answer_{tag}': state.content}}\n"
        f"    state['asked_{tag}'] = True\n"
        f"    await flow.ask_user(question={question!r})\n"
        "    return {'unreachable': True}\n"
    )


def build_megagraph(
    *,
    batch_specs: list[tuple[str, list[tuple[str, dict[str, Any]]]]],
    interrupt_nodes: list[tuple[str, str, str]],
    hitl_queue_slug: str,
) -> dict[str, Any]:
    """Собирает FlowConfig-подобный graph dict.

    batch_specs: [(node_id, calls)] — read/lookup/mutation batches.
    interrupt_nodes: [(node_id, 'ask_user'|'hitl', tag)] — dedicated topology nodes.
    """
    sources = {node_id: python_batch_node_code(calls, tag=node_id) for node_id, calls in batch_specs}
    for node_id, kind, tag in interrupt_nodes:
        if kind == "ask_user":
            code = python_ask_user_node_code(question=f"megaflow question {tag}", tag=tag)
        elif kind == "hitl":
            code = python_hitl_node_code(
                question=f"megaflow operator question {tag}",
                task_title=f"megaflow hitl {tag}",
                queue_slug=hitl_queue_slug,
                tag=tag,
            )
        else:
            raise ValueError(f"Unexpected interrupt node {kind}")
        sources[node_id] = code
    return linear_code_graph(sources, language="python")


# ---------------------------------------------------------------------------
# Driver: A2A session lifecycle + auto-resume + metrics
# ---------------------------------------------------------------------------


@dataclass
class SessionMetrics:
    context_id: str
    started_at: float = 0.0
    completed_at: float = 0.0
    send_seconds: float = 0.0
    ask_user_resumes: int = 0
    hitl_work_item_ids: list[str] = field(default_factory=list)
    final_state: str = ""
    error: str = ""

    @property
    def wall_seconds(self) -> float:
        if not self.completed_at:
            return 0.0
        return self.completed_at - self.started_at


@dataclass
class CohortReport:
    size: int
    wall_seconds: float
    sessions: list[SessionMetrics]

    def summary(self) -> dict[str, Any]:
        done = [s for s in self.sessions if s.final_state == "completed"]
        failed = [s for s in self.sessions if s.error]
        times = sorted(s.wall_seconds for s in done)
        return {
            "size": self.size,
            "completed": len(done),
            "failed": len(failed),
            "wall_seconds": round(self.wall_seconds, 2),
            "throughput_per_min": round(len(done) / self.wall_seconds * 60, 2) if self.wall_seconds else 0,
            "p50_session": round(times[len(times) // 2], 2) if times else 0,
            "p95_session": round(times[int(len(times) * 0.95)], 2) if times else 0,
            "max_session": round(times[-1], 2) if times else 0,
            "send_p50": round(sorted(x.send_seconds for x in self.sessions)[len(self.sessions) // 2], 2),
            "send_max": round(max(x.send_seconds for x in self.sessions), 2),
            "ask_user_resumes": sum(s.ask_user_resumes for s in self.sessions),
            "hitl_completions": sum(len(s.hitl_work_item_ids) for s in self.sessions),
            "hitl_distinct_items": len({wid for s in self.sessions for wid in s.hitl_work_item_ids}),
            "errors": [s.error for s in failed][:5],
        }


async def drive_session(
    client: AsyncClient,
    *,
    flows_base: str,
    flow_id: str,
    session_idx: int,
    run_tag: str,
    worktracker_base: str,
    deadline: float,
    headers: dict[str, str],
) -> SessionMetrics:
    """Полный lifecycle одной mega-flow сессии через A2A с auto-resume."""
    metrics = SessionMetrics(context_id=f"ctx-{run_tag}-{session_idx}", started_at=time.monotonic())
    endpoint = f"{flows_base}/flows/api/v1/{flow_id}"
    a2a = A2AClient()
    try:
        async with asyncio.timeout_at(deadline):
            result = await a2a.send_message(
                endpoint,
                parts=[{"text": f"megaflow run {run_tag} {session_idx}"}],
                context_id=metrics.context_id,
                headers=headers,
                return_immediately=True,
            )
            metrics.send_seconds = time.monotonic() - metrics.started_at
            task_id = str(result.task["id"])
            answered: set[str] = set()
            delay = 0.4
            while True:
                if result.task["id"] != task_id or result.task["contextId"] != metrics.context_id:
                    raise ValueError("A2A task or context changed within the session")
                if result.status == "input-required":
                    match result.task["status"]:
                        case {"message": {
                            "messageId": str(message_id),
                            "metadata": {"platform_interrupt": {"body": dict() as body}},
                        }} if message_id:
                            pass
                        case _:
                            raise ValueError("Missing A2A interrupt body")
                    if body["kind"] == "user_message":
                        # A queued turn can still return the previous question
                        # until a worker updates the task projection.
                        if message_id not in answered:
                            answered.add(message_id)
                            result = await a2a.send_message(
                                endpoint,
                                parts=[{"text": f"answer {run_tag} {session_idx} {metrics.ask_user_resumes}"}],
                                context_id=metrics.context_id,
                                task_id=task_id,
                                headers=headers,
                                # Queue the next turn like the first one. The loop
                                # tracks it to completion under the cohort deadline.
                                return_immediately=True,
                            )
                            metrics.ask_user_resumes += 1
                            delay = 0.4
                            continue
                    elif body["kind"] == "operator_task":
                        work_item_id = body["work_item_id"]
                        if not isinstance(work_item_id, str) or not work_item_id:
                            raise ValueError("Missing operator work item ID")
                        if work_item_id not in metrics.hitl_work_item_ids:
                            done = await client.post(
                                f"{worktracker_base}/worktracker/api/v1/work-items/{work_item_id}/complete",
                                headers=headers,
                                json={"resolution_text": f"operator reply {run_tag}"},
                            )
                            done.raise_for_status()
                            metrics.hitl_work_item_ids.append(work_item_id)
                            delay = 0.4
                    else:
                        raise ValueError(f"Unexpected interrupt {body['kind']}")
                elif result.status not in ("submitted", "working"):
                    metrics.final_state = result.status
                    metrics.completed_at = time.monotonic()
                    if result.status != "completed":
                        metrics.error = f"terminal {result.status}"
                    return metrics
                await asyncio.sleep(delay)
                result = await a2a.get_task(endpoint, task_id, headers=headers)
                delay = min(delay * 2, 4.0)
    except Exception as exc:
        metrics.error = f"{type(exc).__name__}: {str(exc)[:200]}"
        return metrics


async def run_cohort(
    *,
    size: int,
    flows_base: str,
    worktracker_base: str,
    flow_id: str,
    run_tag: str,
    headers: dict[str, str],
    timeout_seconds: float = 600.0,
) -> CohortReport:
    """Запускает cohort из size параллельных сессий и собирает метрики."""
    started_wall = time.monotonic()
    deadline = asyncio.get_running_loop().time() + timeout_seconds
    async with AsyncClient(timeout=30.0, trust_env=False) as client:
        sessions = await asyncio.gather(
            *[
                drive_session(
                    client,
                    flows_base=flows_base,
                    flow_id=flow_id,
                    session_idx=idx,
                    run_tag=run_tag,
                    worktracker_base=worktracker_base,
                    deadline=deadline,
                    headers=headers,
                )
                for idx in range(size)
            ]
        )
    completed_wall = time.monotonic()
    return CohortReport(
        size=size,
        wall_seconds=completed_wall - started_wall,
        sessions=list(sessions),
    )
