"""Ensure a file-only assembly stays out of chat, including the tool round trip."""

from uuid import uuid4

import pytest

from apps.flows.di import FlowsDi
from apps.flows.src.models import FlowConfig
from apps.frontend.di import FrontendDi
from core.files.object_store.gate import FileGate
from core.files.object_store.principals import SystemPrincipal
from tests.core.files.golden.store import store_golden_file
from tests.fixtures.auth import service_client_asgi_auth_context
from tests.flows.e2e.llm_context.harness import (
    cleanup_flow_context,
    run_context_flow,
    single_node_flow,
)


@pytest.mark.asyncio
async def test_assembly_with_references_keeps_source_out_of_chat(
    app,
    di: FlowsDi,
    frontend_di: FrontendDi,
    unique_id: str,
    mock_llm_capture,
    mock_llm_with_queue,
    auth_headers_system: dict[str, str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    _ = app
    flow_id = f"ctx-assembly-{unique_id}"
    output = f"combined-{unique_id}.txt"
    marker = uuid4().hex
    with service_client_asgi_auth_context(auth_headers_system):
        source = await store_golden_file(
            frontend_di.files_service, raw=marker.encode(), original_name=f"part-{unique_id}.txt",
        )
    args = {
        "original_name": output,
        "parts": ["Summary", {"file_id": source.file_id, "checksum": source.checksum}],
    }
    with service_client_asgi_auth_context(auth_headers_system):
        _ = await FlowConfig.create_version(single_node_flow(
            flow_id=flow_id, prompt="Assemble using file references only.", tools=[{"tool_id": "create_file"}],
        ))
    start = len(await mock_llm_capture())
    try:
        _, state = await run_context_flow(
            di=di, flow_id=flow_id, context_id=f"assemble-{unique_id}",
            query=f"Собери файл {output} по ссылке {source.file_id}.", response="Готово",
            capture=mock_llm_capture, mock_llm_with_queue=mock_llm_with_queue,
            auth_headers_system=auth_headers_system,
            queued_responses=[
                {"type": "tool_call", "tool": "create_file", "args": args},
                {"type": "text", "content": "Готово"},
            ],
        )
        calls = (await mock_llm_capture())[start:]
        assert len(calls) >= 2
        assert marker not in repr(calls)
        assert marker not in repr(state.messages)
        assert marker not in caplog.text
        matching = [item for item in state.files if item.original_name == output]
        assert len(matching) == 1, repr(calls[-1])[-2000:]
        created, = matching
        assert created.file_id and created.file_id in repr(state.messages)
        assert created.file_id in repr(calls[-1])
        handle = await FileGate().open(created.file_id, SystemPrincipal("system"))
        data = await handle.read_bytes()
        assert data.count(marker.encode()) == 1 and data.startswith(b"Summary")
    finally:
        await cleanup_flow_context(
            di=di, flow_id=flow_id, namespaces=[], auth_headers_system=auth_headers_system
        )
