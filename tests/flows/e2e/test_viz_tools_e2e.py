"""E2E: agent create_viz via A2A + MockLLM, then Office editor-config / stream / export."""

from __future__ import annotations

import json
import uuid
from typing import Any, cast

import pytest

from core.viz.models import VIZ_CONTENT_TYPE, parse_viz_document_bytes
from tests.fixtures.office_files import document_flow, download_flow_file, wait_for_flow_file
from tests.flows._a2a_v1 import a2a_send_and_wait
from tests.flows.durable_runtime_harness import tool_result_contents
from tests.office.access_helpers import parse_viz_stream_url

pytestmark = [
    pytest.mark.real_taskiq,
    pytest.mark.timeout(180, func_only=True),
    pytest.mark.usefixtures("frontend_service"),
]


def _json_object_from_tool_result(raw: object) -> dict[str, Any] | None:
    if isinstance(raw, dict):
        return cast(dict[str, Any], raw)
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            return None
        if isinstance(parsed, dict):
            return parsed
    return None


@pytest.mark.asyncio
async def test_agent_create_viz_office_roundtrip_and_export(
    flows_client_http,
    office_client_http,
    office_service,
    mock_llm_redis,
    auth_headers_system,
    di,
    unique_id: str,
) -> None:
    _ = office_service
    flow_id = f"viz_tools_{unique_id}"
    context_id = f"ctx-viz-{uuid.uuid4().hex}"
    title = f"AgentFunnel {unique_id}"
    source = "flowchart TD\n  Lead-->Qualify-->Win"
    await mock_llm_redis(
        [
            {
                "type": "tool_call",
                "tool": "create_viz",
                "args": {
                    "kind": "flowchart",
                    "title": title,
                    "source": source,
                },
            },
            {"type": "text", "content": "Visualization created."},
        ]
    )
    async with document_flow(flows_client_http, auth_headers_system, flow_id, kind="viz") as headers:
        await a2a_send_and_wait(
            flows_client_http,
            headers,
            flow_id=flow_id,
            context_id=context_id,
            text="Create a funnel flowchart visualization.",
        )
        session_id = f"{flow_id}:{context_id}"
        state, file = await wait_for_flow_file(di, session_id, lambda ref: ref.original_name.endswith(".viz"))
        assert file.content_type == VIZ_CONTENT_TYPE
        file_id = file.file_id
        assert file_id
        create_result = None
        for value in state.tool_results.values():
            parsed = _json_object_from_tool_result(value)
            if (
                parsed is not None
                and parsed.get("success") is True
                and isinstance(parsed.get("blocks"), list)
                and parsed["blocks"]
                and isinstance(parsed["blocks"][0], dict)
                and parsed["blocks"][0].get("type") == "viz"
            ):
                create_result = parsed
                break
        assert create_result is not None, f"create_viz blocks missing: {state.tool_results}"
        assert create_result["blocks"][0]["type"] == "viz"
        assert create_result["blocks"][0]["file_id"] == file_id

        editor = await office_client_http.get(
            f"/documents/api/v1/files/{file_id}/editor-config",
            headers=headers,
        )
        assert editor.status_code == 200, editor.text
        editor_body = editor.json()
        assert editor_body["handler"] == "viz"
        assert editor_body["viz"]["title"] == title
        stream_url = parse_viz_stream_url(editor_body)
        stream = await office_client_http.get(stream_url)
        assert stream.status_code == 200, stream.text
        document = parse_viz_document_bytes(stream.content)
        assert document.title == title
        assert document.spec.get("source") == source

        await mock_llm_redis(
            [
                {
                    "type": "tool_call",
                    "tool": "export_viz",
                    "args": {"file_id": file_id, "format": "svg"},
                },
                {"type": "text", "content": "Exported SVG."},
            ]
        )
        await a2a_send_and_wait(
            flows_client_http,
            headers,
            flow_id=flow_id,
            context_id=context_id,
            text="Export the visualization to SVG.",
        )
        _, svg = await wait_for_flow_file(di, session_id, lambda ref: ref.original_name.endswith(".svg"))
        assert svg.file_id
        svg_bytes = await download_flow_file(flows_client_http, headers, svg.file_id)
        assert title in svg_bytes.decode("utf-8")
        assert b"<svg" in svg_bytes


@pytest.mark.asyncio
async def test_agent_create_viz_rejects_invalid_args(
    flows_client_http,
    mock_llm_redis,
    auth_headers_system,
    di,
    unique_id: str,
) -> None:
    flow_id = f"viz_tools_neg_{unique_id}"
    context_id = f"ctx-viz-neg-{uuid.uuid4().hex}"
    refusal = "Could not create visualization."
    await mock_llm_redis(
        [
            {
                "type": "tool_call",
                "tool": "create_viz",
                "args": {"kind": "flowchart", "title": f"Bad {unique_id}", "source": ""},
            },
            {"type": "text", "content": refusal},
        ]
    )
    async with document_flow(flows_client_http, auth_headers_system, flow_id, kind="viz") as headers:
        task = await a2a_send_and_wait(
            flows_client_http, headers, flow_id=flow_id, context_id=context_id,
            text="Create a flowchart without source.",
        )
        reply = task["status"]["message"]
        assert reply["role"] == "ROLE_AGENT"
        assert [part["text"] for part in reply["parts"] if "text" in part] == [refusal]

        state = await di.workflow_runtime.get_state(f"{flow_id}:{context_id}")
        assert state is not None
        error, = state.execution_exceptions
        assert (error.source, error.tool_name, error.exception_type) == ("tool", "create_viz", "ValidationError")
        assert error.tool_call_id and "source" in error.message
        tool_result = tool_result_contents(state)[error.tool_call_id]
        assert "ValidationError" in tool_result and "source" in tool_result
        assert not state.files
        assert "create_viz" not in state.tool_results
