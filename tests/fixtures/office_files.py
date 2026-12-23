"""Real Office files shared by the graph and guest SDK tests."""

import asyncio
import time
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from io import BytesIO
from typing import Literal

from docx import Document
from httpx2 import AsyncClient
from openpyxl import Workbook

from apps.flows.di import FlowsDi
from apps.flows.src.state import ExecutionState
from core.files.file_ref import FileRef


@asynccontextmanager
async def document_flow(
    flows_client_http: AsyncClient, auth_headers: dict[str, str], flow_id: str, *, kind: Literal["documents", "viz"] = "documents",
) -> AsyncGenerator[dict[str, str]]:
    """Give the file owner a real flow with the same identity as the signed call."""
    if kind == "viz":
        prompt = "Use viz tools to create and export visualizations."
        tools = ["create_viz", "viz_open_file", "export_viz"]
    else:
        prompt = "Use the provided document tools to edit the attached file."
        tools = ["documents_open_file", "documents_replace_text", "documents_append_text", "documents_update_cells"]
    headers = {**auth_headers, "X-Platform-Namespace": "default"}
    response = await flows_client_http.post(
        "/flows/api/v1/flows/",
        headers=headers,
        json={
            "flow_id": flow_id,
            "name": f"{kind.title()} tools {flow_id}",
            "entry": "main",
            "nodes": {"main": {"node_type": "llm_node", "prompt": prompt, "tools": tools}},
            "edges": [{"from_node": "main", "to_node": None}],
        },
    )
    assert response.status_code == 200, response.text
    try:
        yield headers
    finally:
        deleted = await flows_client_http.delete(f"/flows/api/v1/flows/{flow_id}", headers=headers)
        assert deleted.is_success, deleted.text


async def wait_for_flow_file(
    di: FlowsDi, session_id: str, matches: Callable[[FileRef], bool],
) -> tuple[ExecutionState, FileRef]:
    """Read the file and its tool result from the same persisted revision."""
    for _ in range(50):
        state = await di.workflow_runtime.get_state(session_id)
        if state is not None:
            for item in reversed(state.files):
                if matches(item):
                    assert item.file_id, item.original_name
                    return state, item
        await asyncio.sleep(0.1)
    raise AssertionError(f"File was not persisted in state {session_id!r}")


def docx_bytes(*paragraphs: str) -> bytes:
    doc = Document()
    for paragraph in paragraphs:
        _ = doc.add_paragraph(paragraph)
    out = BytesIO()
    doc.save(out)
    return out.getvalue()


def docx_text(data: bytes) -> str:
    doc = Document(BytesIO(data))
    parts = [p.text for p in doc.paragraphs]
    for table in doc.tables:
        for row in table.rows:
            parts.extend((cell.text for cell in row.cells))
    return "\n".join(parts)


def xlsx_bytes() -> bytes:
    wb = Workbook()
    ws = wb.active
    if ws is None:
        raise RuntimeError("Workbook.active is required")
    ws.title = "Sheet1"
    ws["A1"] = "OLD_CELL"
    ws["B2"] = "keep"
    out = BytesIO()
    wb.save(out)
    return out.getvalue()


async def download_flow_file(flows_client_http: AsyncClient, headers: dict[str, str], file_id: str) -> bytes:
    deadline = time.monotonic() + 30.0
    last_status = 0
    last_body = ""
    while time.monotonic() < deadline:
        response = await flows_client_http.get(
            f"/frontend/api/v1/files/download/{file_id}", headers=headers
        )
        if response.status_code == 200:
            return response.content
        last_status = response.status_code
        last_body = response.text
        if response.status_code != 404:
            break
        await asyncio.sleep(0.2)
    raise AssertionError(
        f"download {file_id!r} failed: status={last_status}, body={last_body}"
    )
