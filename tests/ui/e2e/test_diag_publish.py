"""Диагностика отклонения publish — НЕ КОММИТИТЬ."""
import pytest
from playwright.async_api import Page

from tests.ui.e2e.flows_e2e_helpers import (
    flows_add_sticky_note,
    flows_api_create_flow,
    flows_dataflow_problems_payload,
    flows_doc_flow_id,
    flows_open_editor,
    flows_open_node_editor,
    flows_publish_editor,
    flows_set_selected_llm_prompt,
    flows_toggle_data_wires,
)
from tests.ui.harness import AppUI


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(150)
async def test_diag_publish_rejection(
    flows_ui: AppUI,
    ui_page_system: Page,
    auth_token_system: str,
    unique_id: str,
) -> None:
    page = ui_page_system
    console_lines: list[str] = []
    page.on("console", lambda msg: console_lines.append(f"CONSOLE-{msg.type}: {msg.text[:500]}"))
    page.on("pageerror", lambda err: console_lines.append(f"PAGEERROR: {str(err)[:500]}"))

    flow_id = flows_doc_flow_id("diag_publish", unique_id)
    payload = flows_dataflow_problems_payload(flow_id)
    payload["edges"] = []
    await flows_api_create_flow(flows_ui.origin, auth_token_system, payload)

    await flows_open_editor(page, flows_ui, flow_id)
    await flows_add_sticky_note(page, text="заметка")
    print("STEP note done", flush=True)
    await flows_toggle_data_wires(page)
    print("STEP wires done", flush=True)
    await flows_open_node_editor(page, "llm_1")
    await flows_set_selected_llm_prompt(page, "Отвечай кратко.", node_id="llm_1")
    print("STEP prompt done", flush=True)

    try:
        await flows_publish_editor(page)
        print("PUBLISH: ok", flush=True)
    except AssertionError:
        print("PUBLISH FAILED", flush=True)

    for line in console_lines:
        print(line, flush=True)
    assert False, "diagnostic stop"
