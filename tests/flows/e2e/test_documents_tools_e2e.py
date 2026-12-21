"""E2E coverage for flow document tools over real flows, Office BFF and files storage."""

from __future__ import annotations

import asyncio
import base64
import uuid
from collections.abc import Awaitable, Callable, Sequence
from io import BytesIO

import pytest
from httpx2 import AsyncClient
from openpyxl import load_workbook

from apps.flows.di import FlowsDi
from core.files.file_ref import FileDocumentCapability
from core.types import parse_json_object
from tests.fixtures.office_files import (
    document_flow,
    docx_bytes,
    docx_text,
    download_flow_file,
    xlsx_bytes,
)
from tests.flows._a2a_v1 import SEND_MESSAGE, a2a_rpc, a2a_wait_task_completed

pytestmark = [
    pytest.mark.real_taskiq,
    pytest.mark.timeout(180, func_only=True),
    pytest.mark.usefixtures("frontend_service", "office_service"),
]
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


async def _send_file_message(
    flows_client_http: AsyncClient,
    headers: dict[str, str],
    *,
    flow_id: str,
    context_id: str,
    file_name: str,
    mime_type: str,
    file_bytes: bytes,
) -> None:
    """Enqueue SendMessage without holding a flows granian worker for the graph."""
    response = await flows_client_http.post(
        f"/flows/api/v1/{flow_id}",
        headers=headers,
        json=a2a_rpc(
            SEND_MESSAGE,
            {
                "message": {
                    "messageId": str(uuid.uuid4()),
                    "role": "ROLE_USER",
                    "contextId": context_id,
                    "parts": [
                        {"text": "Edit the attached document."},
                        {
                            "raw": base64.b64encode(file_bytes).decode("ascii"),
                            "filename": file_name,
                            "mediaType": mime_type,
                        },
                    ],
                },
                "configuration": {"returnImmediately": True},
            },
        ),
    )
    assert response.status_code == 200, response.text
    _ = await a2a_wait_task_completed(
        flows_client_http,
        headers,
        flow_id=flow_id,
        data=parse_json_object(response.text),
    )


async def _saved_document(
    di: FlowsDi, *, flow_id: str, context_id: str, file_name: str,
) -> FileDocumentCapability:
    session_id = f"{flow_id}:{context_id}"
    for _ in range(30):
        state = await di.workflow_runtime.get_state(session_id)
        if state is not None:
            for item in reversed(state.files):
                document = item.capabilities.document
                if item.original_name == file_name and document is not None:
                    assert document.file_id == item.file_id
                    assert document.catalog_id
                    assert document.editor_url.startswith("/documents/embed/edit/")
                    return document
        await asyncio.sleep(0.1)
    raise AssertionError(f"Document {file_name!r} was not persisted in state {session_id!r}")


@pytest.mark.asyncio
async def test_agent_edits_uploaded_docx_with_documents_tools(
    flows_client_http: AsyncClient,
    mock_llm_redis: Callable[[Sequence[object]], Awaitable[None]],
    auth_headers_system: dict[str, str],
    di: FlowsDi,
    unique_id: str,
) -> None:
    flow_id = f"documents_docx_{unique_id}"
    context_id = f"ctx-docx-{uuid.uuid4().hex}"
    file_name = f"agent-doc-{unique_id}.docx"
    await mock_llm_redis(
        [
            {
                "type": "tool_call",
                "tool": "documents_open_file",
                "args": {"file_name": file_name},
            },
            {
                "type": "tool_call",
                "tool": "documents_replace_text",
                "args": {
                    "file_name": file_name,
                    "find": "ORIGINAL_TOKEN",
                    "replace": "UPDATED_TOKEN",
                    "match_case": True,
                },
            },
            {
                "type": "tool_call",
                "tool": "documents_append_text",
                "args": {
                    "file_name": file_name,
                    "text": "APPENDED_TOKEN",
                },
            },
            {"type": "text", "content": "Document updated."},
        ]
    )
    async with document_flow(flows_client_http, auth_headers_system, flow_id) as headers:
        await _send_file_message(
            flows_client_http,
            headers,
            flow_id=flow_id,
            context_id=context_id,
            file_name=file_name,
            mime_type=DOCX_MIME,
            file_bytes=docx_bytes("Before ORIGINAL_TOKEN", "Second paragraph"),
        )
        document = await _saved_document(di, flow_id=flow_id, context_id=context_id, file_name=file_name)
        stored = await download_flow_file(flows_client_http, headers, document.file_id)
        text = docx_text(stored)
        assert "UPDATED_TOKEN" in text
        assert "APPENDED_TOKEN" in text
        assert "ORIGINAL_TOKEN" not in text


@pytest.mark.asyncio
async def test_agent_updates_uploaded_xlsx_with_documents_tool(
    flows_client_http: AsyncClient,
    mock_llm_redis: Callable[[Sequence[object]], Awaitable[None]],
    auth_headers_system: dict[str, str],
    di: FlowsDi,
    unique_id: str,
) -> None:
    flow_id = f"documents_xlsx_{unique_id}"
    context_id = f"ctx-xlsx-{uuid.uuid4().hex}"
    file_name = f"agent-sheet-{unique_id}.xlsx"
    await mock_llm_redis(
        [
            {
                "type": "tool_call",
                "tool": "documents_open_file",
                "args": {"file_name": file_name},
            },
            {
                "type": "tool_call",
                "tool": "documents_update_cells",
                "args": {
                    "file_name": file_name,
                    "sheet": "Sheet1",
                    "cells": {"A1": "UPDATED_CELL", "B2": 42},
                },
            },
            {"type": "text", "content": "Spreadsheet updated."},
        ]
    )
    async with document_flow(flows_client_http, auth_headers_system, flow_id) as headers:
        await _send_file_message(
            flows_client_http,
            headers,
            flow_id=flow_id,
            context_id=context_id,
            file_name=file_name,
            mime_type=XLSX_MIME,
            file_bytes=xlsx_bytes(),
        )
        document = await _saved_document(di, flow_id=flow_id, context_id=context_id, file_name=file_name)
        stored = await download_flow_file(flows_client_http, headers, document.file_id)
        rows = tuple(load_workbook(BytesIO(stored))["Sheet1"].values)
        assert rows[0][0] == "UPDATED_CELL"
        assert rows[1][1] == 42
