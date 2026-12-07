"""Диагностика отклонения publish — НЕ КОММИТИТЬ."""
import re
import pytest
from playwright.async_api import Page

from tests.ui.e2e.flows_e2e_helpers import (
    flows_api_create_flow,
    flows_dataflow_problems_payload,
    flows_doc_flow_id,
    flows_open_editor,
    flows_open_node_editor,
    flows_publish_editor,
    flows_set_selected_llm_prompt,
)
from tests.ui.harness import AppUI


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(120)
async def test_diag_publish_rejection(
    flows_ui: AppUI,
    ui_page_system: Page,
    auth_token_system: str,
    unique_id: str,
) -> None:
    page = ui_page_system
    console_lines: list[str] = []
    page.on("console", lambda msg: console_lines.append(f"CONSOLE-{msg.type}: {msg.text[:400]}"))
    page.on("pageerror", lambda err: console_lines.append(f"PAGEERROR: {str(err)[:400]}"))

    flow_id = flows_doc_flow_id("diag_publish", unique_id)
    payload = flows_dataflow_problems_payload(flow_id)
    payload["edges"] = []
    await flows_api_create_flow(flows_ui.origin, auth_token_system, payload)

    await flows_open_editor(page, flows_ui, flow_id)
    await flows_open_node_editor(page, "llm_1")
    await flows_set_selected_llm_prompt(page, "Отвечай кратко и по делу.", node_id="llm_1")

    # смотрим состояние branchData перед публикацией
    node_snapshot = await page.evaluate(
        """() => {
            const els = document.querySelectorAll('flow-editor-page');
            if (!els.length) return 'no editor page';
            const page_el = els[0];
            const editor = page_el.editor ?? page_el._editor ?? null;
            if (!editor) return 'no editor ref';
            const data = editor.state?.branchData;
            if (!data) return 'no branchData';
            return JSON.stringify({ nodes: data.nodes, edges: data.edges, entry: data.entry });
        }"""
    )
    print("BRANCHDATA:", str(node_snapshot)[:1500])

    try:
        await flows_publish_editor(page)
        print("PUBLISH: ok")
    except AssertionError as exc:
        print("PUBLISH FAILED:", str(exc)[:200])

    for line in console_lines:
        print(line)
    assert False, "diagnostic stop"
