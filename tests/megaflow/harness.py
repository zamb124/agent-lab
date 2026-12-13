"""MegaFlow harness: codegen mega-graph + A2A driver с auto-resume + метрики.

Вертикальный срез end-to-end pipeline. Полнота покрытия — отдельная метрика
(matrix compiler), здесь — исполнение и измерение.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from httpx2 import AsyncClient

# ---------------------------------------------------------------------------
# Codegen: python mega-flow graph
# ---------------------------------------------------------------------------

# Каждая запись — один вызов capability внутри batch-ноды.
# Oracle: вызов не бросил исключение; результат JSON-сериализуем.
BatchCall = tuple[str, dict[str, Any]]  # (sdk expression args dict by capability name)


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
    language_code_nodes: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Собирает FlowConfig-подобный graph dict.

    batch_specs: [(node_id, calls)] — read/lookup/mutation batches.
    interrupt_nodes: [(node_id, 'ask_user'|'hitl', tag)] — dedicated topology nodes.
    """
    nodes: dict[str, Any] = {}
    order: list[str] = []
    for node_id, calls in batch_specs:
        nodes[node_id] = {
            "node_type": "code",
            "language": "python",
            "code": python_batch_node_code(calls, tag=node_id),
        }
        order.append(node_id)
    for node_id, kind, tag in interrupt_nodes:
        if kind == "ask_user":
            code = python_ask_user_node_code(question=f"megaflow question {tag}", tag=tag)
        else:
            code = python_hitl_node_code(
                question=f"megaflow operator question {tag}",
                task_title=f"megaflow hitl {tag}",
                queue_slug=hitl_queue_slug,
                tag=tag,
            )
        nodes[node_id] = {"node_type": "code", "language": "python", "code": code}
        order.append(node_id)
    if language_code_nodes:
        for node_id, (language, code) in language_code_nodes.items():
            nodes[node_id] = {"node_type": "code", "language": language, "code": code}
            order.append(node_id)
    edges = []
    for a, b in zip(order, order[1:], strict=False):
        edges.append({"from_node": a, "to_node": b})
    edges.append({"from_node": order[-1], "to_node": None})
    return {"entry": order[0], "nodes": nodes, "edges": edges}


# ---------------------------------------------------------------------------
# Driver: A2A session lifecycle + auto-resume + metrics
# ---------------------------------------------------------------------------


@dataclass
class SessionMetrics:
    session_idx: int
    context_id: str
    task_id: str = ""
    started_at: float = 0.0
    completed_at: float = 0.0
    send_seconds: float = 0.0
    ask_user_resumes: int = 0
    hitl_completions: int = 0
    hitl_work_item_ids: list[str] = field(default_factory=list)
    polls: int = 0
    final_state: str = ""
    error: str = ""
    state_transitions: list[tuple[float, str]] = field(default_factory=list)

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
    started_at: float
    completed_at: float

    def summary(self) -> dict[str, Any]:
        done = [s for s in self.sessions if s.final_state == "TASK_STATE_COMPLETED"]
        failed = [s for s in self.sessions if s.error or s.final_state == "TASK_STATE_FAILED"]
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
            "hitl_completions": sum(s.hitl_completions for s in self.sessions),
            "hitl_distinct_items": len({wid for s in self.sessions for wid in s.hitl_work_item_ids}),
            "errors": [s.error for s in failed][:5],
        }


TASK_STATES_OPEN = {"TASK_STATE_SUBMITTED", "TASK_STATE_WORKING", "TASK_STATE_INPUT_REQUIRED"}


def _task_state(task: dict[str, Any]) -> str:
    return str(task.get("status", {}).get("state", ""))


def _interrupt_body(task: dict[str, Any]) -> dict[str, Any]:
    """platform_interrupt body: status.message.metadata (основной путь) или task.metadata."""
    candidates: list[dict[str, Any]] = []
    status = task.get("status")
    if isinstance(status, dict):
        message = status.get("message")
        if isinstance(message, dict) and isinstance(message.get("metadata"), dict):
            candidates.append(message["metadata"])
    if isinstance(task.get("metadata"), dict):
        candidates.append(task["metadata"])
    for meta in candidates:
        irq = meta.get("platform_interrupt")
        if isinstance(irq, dict) and isinstance(irq.get("body"), dict):
            return irq["body"]
    return {}


def _interrupt_kind(task: dict[str, Any]) -> str:
    return str(_interrupt_body(task).get("kind", ""))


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
    metrics = SessionMetrics(
        session_idx=session_idx,
        context_id=f"ctx-{run_tag}-{session_idx}",
        started_at=time.monotonic(),
    )
    try:
        send = await client.post(
            f"{flows_base}/flows/api/v1/{flow_id}",
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": str(uuid.uuid4()),
                "method": "SendMessage",
                "params": {
                    "message": {
                        "role": "ROLE_USER",
                        "parts": [{"text": f"megaflow run {run_tag} {session_idx}"}],
                        "messageId": str(uuid.uuid4()),
                        "contextId": metrics.context_id,
                    }
                },
            },
            timeout=300.0,
        )
        metrics.send_seconds = time.monotonic() - metrics.started_at
        if send.status_code != 200:
            metrics.error = f"send status {send.status_code}: {send.text[:200]}"
            return metrics
        body = send.json()
        if "error" in body:
            metrics.error = f"send rpc error: {str(body['error'])[:200]}"
            return metrics
        task = body["result"]["task"]
        metrics.task_id = task["id"]
        metrics.state_transitions.append((time.monotonic(), _task_state(task)))

        while time.monotonic() < deadline:
            state = _task_state(task)
            if state not in TASK_STATES_OPEN:
                metrics.final_state = state
                metrics.completed_at = time.monotonic()
                if state != "TASK_STATE_COMPLETED" and not metrics.error:
                    metrics.error = f"terminal {state}"
                return metrics
            if state == "TASK_STATE_INPUT_REQUIRED":
                kind = _interrupt_kind(task)
                if kind == "operator_task":
                    pending_id = str(_interrupt_body(task).get("work_item_id") or "")
                    if pending_id and pending_id in metrics.hitl_work_item_ids:
                        await asyncio.sleep(0.4)
                        polled = await _poll_task(
                            client,
                            flows_base=flows_base,
                            flow_id=flow_id,
                            metrics=metrics,
                            headers=headers,
                        )
                        if polled:
                            task = polled
                        continue
                    completed, work_item_id = await _complete_operator_task(
                        client,
                        worktracker_base=worktracker_base,
                        task=task,
                        headers=headers,
                        run_tag=run_tag,
                    )
                    if not completed:
                        metrics.error = f"operator work item completion failed: {work_item_id}"
                        return metrics
                    metrics.hitl_completions += 1
                    metrics.hitl_work_item_ids.append(work_item_id)
                else:
                    answered = await _send_resume_message(
                        client,
                        flows_base=flows_base,
                        flow_id=flow_id,
                        task=task,
                        headers=headers,
                        text=f"answer {run_tag} {session_idx} {metrics.ask_user_resumes}",
                    )
                    if answered is not True:
                        metrics.error = f"resume message failed: {answered}"
                        return metrics
                    metrics.ask_user_resumes += 1
            await asyncio.sleep(0.4)
            metrics.polls += 1
            get = await client.post(
                f"{flows_base}/flows/api/v1/{flow_id}",
                headers=headers,
                json={
                    "jsonrpc": "2.0",
                    "id": str(uuid.uuid4()),
                    "method": "GetTask",
                    "params": {"id": metrics.task_id},
                },
                timeout=120.0,
            )
            if get.status_code != 200:
                continue
            gbody = get.json()
            if "error" not in gbody:
                task = gbody["result"]
                task_state = _task_state(task)
                if not metrics.state_transitions or metrics.state_transitions[-1][1] != task_state:
                    metrics.state_transitions.append((time.monotonic(), task_state))
        metrics.error = "deadline exceeded"
        return metrics
    except Exception as exc:
        metrics.error = f"{type(exc).__name__}: {str(exc)[:200]}"
        return metrics


async def _poll_task(
    client: AsyncClient,
    *,
    flows_base: str,
    flow_id: str,
    metrics: SessionMetrics,
    headers: dict[str, str],
) -> dict[str, Any]:
    get = await client.post(
        f"{flows_base}/flows/api/v1/{flow_id}",
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": str(uuid.uuid4()),
            "method": "GetTask",
            "params": {"id": metrics.task_id},
        },
        timeout=30.0,
    )
    if get.status_code != 200:
        return {}
    gbody = get.json()
    if "error" in gbody:
        return {}
    return gbody["result"]


async def _complete_operator_task(
    client: AsyncClient,
    *,
    worktracker_base: str,
    task: dict[str, Any],
    headers: dict[str, str],
    run_tag: str,
) -> bool:
    """Находит WorkItem operator handoff по interrupt metadata и завершает его."""
    body = _interrupt_body(task)
    work_item_id = body.get("work_item_id")
    if not work_item_id:
        return False, ""
    done = await client.post(
        f"{worktracker_base}/worktracker/api/v1/work-items/{work_item_id}/complete",
        headers=headers,
        json={"resolution_text": f"operator reply {run_tag}"},
        timeout=30.0,
    )
    return done.status_code == 200, str(work_item_id)


async def _send_resume_message(
    client: AsyncClient,
    *,
    flows_base: str,
    flow_id: str,
    task: dict[str, Any],
    headers: dict[str, str],
    text: str,
) -> bool:
    send = await client.post(
        f"{flows_base}/flows/api/v1/{flow_id}",
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": str(uuid.uuid4()),
            "method": "SendMessage",
            "params": {
                "message": {
                    "role": "ROLE_USER",
                    "parts": [{"text": text}],
                    "messageId": str(uuid.uuid4()),
                    "taskId": task["id"],
                    "contextId": task.get("contextId") or task.get("context_id"),
                }
            },
        },
        timeout=30.0,
    )
    if send.status_code != 200:
        return f"status {send.status_code}: {send.text[:300]}"
    body = send.json()
    if "error" in body:
        return f"rpc error: {str(body['error'])[:300]}"
    return True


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
    deadline = started_wall + timeout_seconds
    async with AsyncClient(timeout=320.0) as client:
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
        started_at=started_wall,
        completed_at=completed_wall,
    )
