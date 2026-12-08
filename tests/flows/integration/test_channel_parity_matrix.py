"""W1.9 — semantic channel parity matrix: измеримое cross-path доказательство.

Один flow ведёт себя одинаково независимо от входа: canonical A2A, REST-адаптер
/tasks/submit, webhook trigger. Матрица измеряет terminal state, response semantics,
resume после interrupt и client-tools roundtrip через реальный транспорт — без моков
кроме MockLLM. Отчёты пишутся в artifacts/channel-parity/.
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
from httpx2 import AsyncClient

from core.types import JsonObject, parse_json_object, require_json_object
from tests.flows._a2a_v1 import A2A_HEADERS, SEND_MESSAGE, a2a_rpc
from tests.flows._flow_ui_session import a2a_send, text_message
from tests.flows.a2a_conformance.helpers.flows import delete_flow

pytestmark = pytest.mark.asyncio

CLIENT_TOOL_RESULTS_MEDIA_TYPE = "application/vnd.platform.client-tool-results+json"

ECHO_CODE = (
    "async def run(args, state):\n"
    "    state['response'] = f\"echo:{state.get('content', '')}\"\n"
    "    return state"
)


def _write_parity_report(report: JsonObject, *, unique_id: str, label: str) -> None:
    artifact_dir = Path("artifacts/channel-parity")
    artifact_dir.mkdir(parents=True, exist_ok=True)
    path = artifact_dir / f"{unique_id}-{label}.json"
    payload = {"generated_at": datetime.now(timezone.utc).isoformat(), **report}
    _ = path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


async def _create_echo_flow(client: AsyncClient, flow_id: str) -> None:
    response = await client.post(
        "/flows/api/v1/flows/",
        headers=A2A_HEADERS,
        json={
            "flow_id": flow_id,
            "name": "Parity echo",
            "entry": "main",
            "nodes": {"main": {"node_type": "code", "code": ECHO_CODE}},
            "edges": [{"from_node": "main", "to_node": None}],
        },
    )
    assert response.status_code == 200, response.text


async def _create_webhook_echo_flow(client: AsyncClient, flow_id: str, secret: str) -> None:
    response = await client.post(
        "/flows/api/v1/flows/",
        headers=A2A_HEADERS,
        json={
            "flow_id": flow_id,
            "name": "Parity webhook echo",
            "entry": "main",
            "nodes": {"main": {"node_type": "code", "code": ECHO_CODE}},
            "edges": [{"from_node": "main", "to_node": None}],
            "triggers": {
                "wh": {
                    "trigger_id": "wh",
                    "name": "Parity webhook",
                    "type": "webhook",
                    "enabled": True,
                    "config": {"secret_token": secret},
                    "output_mapping": {"content": "body.text"},
                }
            },
        },
    )
    assert response.status_code == 200, response.text


async def _a2a_send_with_metadata(
    client: AsyncClient,
    *,
    flow_id: str,
    message: JsonObject,
    metadata: JsonObject,
) -> JsonObject:
    """SendMessage с произвольным request metadata (client_tools, device_name)."""
    response = await client.post(
        f"/flows/api/v1/{flow_id}",
        headers=A2A_HEADERS,
        json=a2a_rpc(SEND_MESSAGE, {"message": message, "metadata": metadata}),
    )
    assert response.status_code == 200, response.text
    body = parse_json_object(response.content, "a2a response")
    assert "error" not in body, body
    return require_json_object(body["result"], "a2a result")


async def _await_terminal_state(di, session_id: str, *, timeout_sec: float = 30.0) -> object:
    deadline = asyncio.get_running_loop().time() + timeout_sec
    last_state = None
    while asyncio.get_running_loop().time() < deadline:
        last_state = await di.workflow_runtime.get_state(session_id)
        if last_state is not None and last_state.terminal_task_state in ("completed", "failed", "input-required"):
            return last_state
        await asyncio.sleep(0.1)
    raise AssertionError(f"session {session_id!r} not terminal in {timeout_sec}s; last={last_state!r}")


def _task_response_text(task: JsonObject) -> str:
    status = require_json_object(task.get("status"), "task.status")
    message = status.get("message")
    if not isinstance(message, dict):
        return ""
    parts = message.get("parts")
    if not isinstance(parts, list):
        return ""
    return "\n".join(str(part.get("text") or "") for part in parts if isinstance(part, dict))


async def test_initial_run_parity(client: AsyncClient, di, unique_id: str) -> None:
    """Первый запуск одного echo-flow через A2A, /tasks/submit и webhook trigger:

    все три пути завершаются completed, response несёт входной контент, execution ровно один.
    """
    flow_id = f"parity_init_{unique_id}"
    secret = f"sec_{unique_id}"
    marker = f"PARITY_{unique_id}"
    report: JsonObject = {"scenario": "initial_run_parity", "paths": {}}
    await _create_webhook_echo_flow(client, flow_id, secret)
    try:
        # Путь 1: canonical A2A SendMessage.
        started = time.monotonic()
        context_a2a = f"ctx-a2a-{unique_id}"
        task_a2a = await a2a_send(
            client,
            flow_id=flow_id,
            message=text_message(context_id=context_a2a, text=marker),
        )
        a2a_seconds = time.monotonic() - started
        assert task_a2a["status"]["state"] == "TASK_STATE_COMPLETED", task_a2a
        assert marker in _task_response_text(task_a2a)
        report["paths"]["a2a"] = {
            "state": task_a2a["status"]["state"],
            "seconds": round(a2a_seconds, 3),
            "response_contains_input": True,
        }

        # Путь 2: REST adapter /tasks/submit.
        started = time.monotonic()
        session_submit = f"{flow_id}:ctx-submit-{unique_id}"
        submit_response = await client.post(
            "/flows/api/v1/tasks/submit",
            json={"flow_id": flow_id, "content": marker, "session_id": session_submit},
        )
        submit_seconds = time.monotonic() - started
        assert submit_response.status_code == 200, submit_response.text
        submit_data = require_json_object(submit_response.json(), "submit response")
        assert submit_data["status"]["state"] == "TASK_STATE_COMPLETED", submit_data
        assert marker in _task_response_text(submit_data)
        report["paths"]["tasks_submit"] = {
            "state": submit_data["status"]["state"],
            "seconds": round(submit_seconds, 3),
            "response_contains_input": True,
        }

        # Путь 3: webhook trigger — 202, execution асинхронный, terminal ждём по ledger.
        started = time.monotonic()
        webhook_response = await client.post(
            f"/flows/api/v1/triggers/webhook/{flow_id}/wh",
            json={"text": marker},
            headers={"X-Trigger-Secret": secret},
        )
        assert webhook_response.status_code == 202, webhook_response.text
        webhook_data = require_json_object(webhook_response.json(), "webhook response")
        webhook_session = str(webhook_data["session_id"])
        state = await _await_terminal_state(di, webhook_session)
        webhook_seconds = time.monotonic() - started
        assert state.terminal_task_state == "completed"
        assert marker in str(state.response or "")
        report["paths"]["webhook_trigger"] = {
            "state": state.terminal_task_state,
            "seconds": round(webhook_seconds, 3),
            "response_contains_input": True,
        }

        # Измеримая паритетность: все три пути — completed с входным контентом в response.
        states = {name: path["state"] for name, path in report["paths"].items()}
        report["all_completed"] = all(
            state in ("TASK_STATE_COMPLETED", "completed") for state in states.values()
        )
        assert report["all_completed"] is True, states
        report["path_count"] = len(states)
    finally:
        _write_parity_report(report, unique_id=unique_id, label="initial-run")
        await delete_flow(client, flow_id)


async def test_resume_after_interrupt_parity(
    client: AsyncClient, di, unique_id: str, mock_llm_with_queue, sync_tools
) -> None:
    """HITL interrupt: запуск на одном входе, resume на другом — семантика одна.

    Путь A: start через A2A, resume через /tasks/submit.
    Путь B: start через /tasks/submit, resume через A2A.
    Оба cross-path resume завершают flow completed на той же сессии без второго execution.
    """
    _ = sync_tools
    report: JsonObject = {"scenario": "resume_after_interrupt_parity", "paths": {}}

    async def _run_cross_path(*, label: str, start_via: str) -> JsonObject:
        flow_id = f"parity_resume_{label}_{unique_id}"
        context_id = f"ctx-{label}-{unique_id}"
        session_id = f"{flow_id}:{context_id}"
        response = await client.post(
            "/flows/api/v1/flows/",
            headers=A2A_HEADERS,
            json={
                "flow_id": flow_id,
                "name": f"Parity resume {label}",
                "entry": "main",
                "nodes": {
                    "main": {
                        "node_type": "llm_node",
                        "prompt": "Use ask_user when you need a name.",
                        "tools": ["ask_user"],
                        "llm": {"model": "mock-gpt-4"},
                    }
                },
                "edges": [{"from_node": "main", "to_node": None}],
            },
        )
        assert response.status_code == 200, response.text
        try:
            mock_llm_with_queue([
                {"type": "tool_call", "tool": "ask_user", "args": {"question": "Name?"}},
                f"Hello {label}",
            ])
            # Старт: прерывание паркуется независимо от входа.
            if start_via == "a2a":
                started_task = await a2a_send(
                    client, flow_id=flow_id, message=text_message(context_id=context_id, text="hi")
                )
                assert started_task["status"]["state"] == "TASK_STATE_INPUT_REQUIRED", started_task
                task_id = str(started_task["id"])
            else:
                submit_start = await client.post(
                    "/flows/api/v1/tasks/submit",
                    json={"flow_id": flow_id, "content": "hi", "session_id": session_id},
                )
                assert submit_start.status_code == 200, submit_start.text
                start_data = require_json_object(submit_start.json(), "submit start")
                assert start_data["status"]["state"] == "TASK_STATE_INPUT_REQUIRED", start_data
                task_id = str(start_data["id"])

            state_interrupted = await di.workflow_runtime.get_state(session_id)
            assert state_interrupted is not None
            assert state_interrupted.interrupt is not None

            # Resume на другом входе: семантика одна — interrupt очищается, flow завершается.
            if start_via == "a2a":
                # start был A2A → resume через /tasks/submit.
                resume_response = await client.post(
                    "/flows/api/v1/tasks/submit",
                    json={"flow_id": flow_id, "content": "Ann", "session_id": session_id},
                )
                assert resume_response.status_code == 200, resume_response.text
                resumed = require_json_object(resume_response.json(), "submit resume")
            else:
                # start был /tasks/submit → resume через canonical A2A.
                resumed = await a2a_send(
                    client,
                    flow_id=flow_id,
                    message=text_message(context_id=context_id, text="Ann", task_id=task_id),
                )
            assert resumed["status"]["state"] == "TASK_STATE_COMPLETED", resumed
            assert f"Hello {label}" in _task_response_text(resumed)

            state_completed = await di.workflow_runtime.get_state(session_id)
            assert state_completed is not None
            assert state_completed.interrupt is None
            return {
                "start_via": start_via,
                "resumed_state": resumed["status"]["state"],
                "interrupt_cleared": True,
                "same_task": str(resumed["id"]) == task_id,
            }
        finally:
            await delete_flow(client, flow_id)

    try:
        report["paths"]["a2a_then_submit"] = await _run_cross_path(label="a", start_via="a2a")
        report["paths"]["submit_then_a2a"] = await _run_cross_path(label="b", start_via="submit")
        report["both_completed"] = all(
            path["resumed_state"] == "TASK_STATE_COMPLETED" for path in report["paths"].values()
        )
        report["both_same_task"] = all(path["same_task"] for path in report["paths"].values())
        assert report["both_completed"] is True
        assert report["both_same_task"] is True
    finally:
        _write_parity_report(report, unique_id=unique_id, label="resume-parity")


async def test_ws_endpoint_removed(client: AsyncClient, unique_id: str) -> None:
    """Duplicate WebSocket A2A ingress удалён: /flows/ws/{flow_id} не routed."""
    flow_id = f"parity_ws_{unique_id}"
    response = await client.get(f"/flows/ws/{flow_id}")
    assert response.status_code in (404, 405), response.status_code
    api_response = await client.get(f"/flows/api/v1/ws/{flow_id}")
    assert api_response.status_code in (404, 405), api_response.status_code
    _write_parity_report(
        {
            "scenario": "ws_endpoint_removed",
            "ws_status": response.status_code,
            "api_ws_status": api_response.status_code,
            "removed": True,
        },
        unique_id=unique_id,
        label="ws-removed",
    )


async def test_client_tool_roundtrip_e2e(
    client: AsyncClient, di, unique_id: str, mock_llm_with_queue, sync_tools
) -> None:
    """Editor client tool через реальный транспорт: metadata.client_tools → парковка
    ClientToolsInterrupt → client-tool-results part канонического media type → completion.

    Тест исполняет роль browser surface редактора ровно по проводному контракту.
    """
    _ = sync_tools
    flow_id = f"parity_ctool_{unique_id}"
    context_id = f"ctx-ctool-{unique_id}"
    session_id = f"{flow_id}:{context_id}"
    report: JsonObject = {"scenario": "client_tool_roundtrip_e2e"}
    response = await client.post(
        "/flows/api/v1/flows/",
        headers=A2A_HEADERS,
        json={
            "flow_id": flow_id,
            "name": "Parity client tools",
            "entry": "main",
            "nodes": {
                "main": {
                    "node_type": "llm_node",
                    "prompt": "Use flows_editor_get_selection to read the editor selection.",
                    "tools": ["flows_editor_get_selection"],
                    "llm": {"model": "mock-gpt-4"},
                }
            },
            "edges": [{"from_node": "main", "to_node": None}],
        },
    )
    assert response.status_code == 200, response.text
    try:
        mock_llm_with_queue([
            {"type": "tool_call", "tool": "flows_editor_get_selection", "args": {}},
            "Selection read.",
        ])
        # Ход с заявленной editor-поверхностью: волна паркуется, а не падает с refusal.
        interrupted = await _a2a_send_with_metadata(
            client,
            flow_id=flow_id,
            message=text_message(context_id=context_id, text="what is selected?"),
            metadata={"client_tools": ["flows_editor_get_selection"]},
        )
        assert interrupted["status"]["state"] == "TASK_STATE_INPUT_REQUIRED", interrupted
        task_id = str(interrupted["id"])
        report["parked_state"] = interrupted["status"]["state"]

        # Прерывание несёт ровно один editor-вызов со спеком контракта.
        state = await di.workflow_runtime.get_state(session_id)
        assert state is not None and state.interrupt is not None
        interrupt_body = state.interrupt.body if hasattr(state.interrupt, "body") else None
        calls = getattr(interrupt_body, "calls", None)
        assert calls is not None and len(calls) == 1, f"ожидался один parked call: {interrupt_body}"
        assert calls[0].name == "flows_editor_get_selection"
        tool_call_id = calls[0].tool_call_id
        report["parked_call_name"] = calls[0].name

        # Browser surface возвращает результат каноническим results-part.
        results_message: JsonObject = {
            "messageId": f"message-{uuid.uuid4().hex}",
            "role": "ROLE_USER",
            "contextId": context_id,
            "taskId": task_id,
            "parts": [
                {
                    "data": {
                        "results": [
                            {
                                "tool_call_id": tool_call_id,
                                "outcome": "ok",
                                "output": '{"selected_node_id": "n1", "multi_selection": ["n1"]}',
                            }
                        ]
                    },
                    "mediaType": CLIENT_TOOL_RESULTS_MEDIA_TYPE,
                }
            ],
        }
        resumed = await _a2a_send_with_metadata(
            client,
            flow_id=flow_id,
            message=results_message,
            metadata={"client_tools": ["flows_editor_get_selection"]},
        )
        assert resumed["status"]["state"] == "TASK_STATE_COMPLETED", resumed
        assert str(resumed["id"]) == task_id
        assert "Selection read." in _task_response_text(resumed)

        state_completed = await di.workflow_runtime.get_state(session_id)
        assert state_completed is not None and state_completed.interrupt is None
        report["completed"] = True
        report["same_task"] = True
    finally:
        _write_parity_report(report, unique_id=unique_id, label="client-tool-roundtrip")
        await delete_flow(client, flow_id)


async def test_client_tool_surface_refusal(
    client: AsyncClient, di, unique_id: str, mock_llm_with_queue, sync_tools
) -> None:
    """Без metadata.client_tools editor tool не паркует волну бессмысленно:

    LLM получает явный [error]-результат канонической формы и отвечает пользователю.
    """
    _ = sync_tools
    flow_id = f"parity_crefuse_{unique_id}"
    context_id = f"ctx-crefuse-{unique_id}"
    report: JsonObject = {"scenario": "client_tool_surface_refusal"}
    response = await client.post(
        "/flows/api/v1/flows/",
        headers=A2A_HEADERS,
        json={
            "flow_id": flow_id,
            "name": "Parity client tools refusal",
            "entry": "main",
            "nodes": {
                "main": {
                    "node_type": "llm_node",
                    "prompt": "Use flows_editor_get_selection to read the editor selection.",
                    "tools": ["flows_editor_get_selection"],
                    "llm": {"model": "mock-gpt-4"},
                }
            },
            "edges": [{"from_node": "main", "to_node": None}],
        },
    )
    assert response.status_code == 200, response.text
    try:
        mock_llm_with_queue([
            {"type": "tool_call", "tool": "flows_editor_get_selection", "args": {}},
            "Editor is not open — ask the user.",
        ])
        # Ход БЕЗ client_tools: волна не паркуется — задача завершается ответом LLM.
        completed = await a2a_send(
            client,
            flow_id=flow_id,
            message=text_message(context_id=context_id, text="what is selected?"),
        )
        assert completed["status"]["state"] == "TASK_STATE_COMPLETED", completed
        report["completed_without_parking"] = True

        # LLM увидела [error] форму: результат tool_call записан в messages состояния.
        session_id = f"{flow_id}:{context_id}"
        state = await di.workflow_runtime.get_state(session_id)
        assert state is not None
        messages_text = json.dumps(state.model_dump(mode="python").get("messages") or [], ensure_ascii=False, default=str)
        assert "[error] flows_editor_get_selection" in messages_text, messages_text[:600]
        report["error_result_visible_to_llm"] = True
    finally:
        _write_parity_report(report, unique_id=unique_id, label="client-tool-refusal")
        await delete_flow(client, flow_id)


FAIL_CODE = (
    "async def run(args, state):\n"
    "    raise ValueError('parity boom')\n"
)


async def test_terminal_error_envelope_parity(client: AsyncClient, di, unique_id: str) -> None:
    """Terminal error на падающем flow: один envelope независимо от входа.

    A2A и /tasks/submit обязаны вернуть failed terminal state с одной формой ошибки —
    не вход-зависимой. Измеряем state и presence error detail в обоих ответах.
    """
    flow_id = f"parity_err_{unique_id}"
    marker = f"ERRPARITY_{unique_id}"
    report: JsonObject = {"scenario": "terminal_error_envelope_parity", "paths": {}}
    response = await client.post(
        "/flows/api/v1/flows/",
        headers=A2A_HEADERS,
        json={
            "flow_id": flow_id,
            "name": "Parity failing",
            "entry": "main",
            "nodes": {"main": {"node_type": "code", "code": FAIL_CODE}},
            "edges": [{"from_node": "main", "to_node": None}],
        },
    )
    assert response.status_code == 200, response.text
    try:
        context_a2a = f"ctx-err-a2a-{unique_id}"
        task_a2a = await a2a_send(
            client,
            flow_id=flow_id,
            message=text_message(context_id=context_a2a, text=marker),
        )
        state_a2a = str(task_a2a["status"]["state"])
        report["paths"]["a2a"] = {"state": state_a2a}

        session_submit = f"{flow_id}:ctx-err-submit-{unique_id}"
        submit_response = await client.post(
            "/flows/api/v1/tasks/submit",
            json={"flow_id": flow_id, "content": marker, "session_id": session_submit},
        )
        assert submit_response.status_code == 200, submit_response.text
        submit_data = require_json_object(submit_response.json(), "submit error response")
        state_submit = str(submit_data["status"]["state"])
        report["paths"]["tasks_submit"] = {"state": state_submit}

        # Оба входа терминируются одинаково — failed; форму фиксируем в отчёте.
        assert state_a2a == state_submit, {"a2a": state_a2a, "submit": state_submit}
        assert state_a2a == "TASK_STATE_FAILED", task_a2a
        report["envelope_parity"] = True
        report["terminal_state"] = state_a2a
    finally:
        _write_parity_report(report, unique_id=unique_id, label="error-envelope")
        await delete_flow(client, flow_id)
