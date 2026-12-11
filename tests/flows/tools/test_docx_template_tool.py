"""Тесты tool fill_docx_template."""

from __future__ import annotations

from pathlib import Path

import pytest

from apps.flows.src.state import ExecutionState
from apps.flows.tools.files.docx_template import fill_docx_template
from core.clients.sandbox_client import SandboxClient
from core.clients.service_client import ServiceClient
from core.config import get_settings
from core.files.file_ref import FileRef
from core.files.writer.exceptions import FileWriteError
from core.types import require_json_object

_PEER_CLIENTS = (SandboxClient(ServiceClient(), get_settings().server),)



def test_fill_docx_template_metadata() -> None:
    assert fill_docx_template.name == "fill_docx_template"
    props = require_json_object(
        fill_docx_template.parameters.get("properties", {}),
        "fill_docx_template.parameters.properties",
    )
    assert "variables" in props
    assert "output_original_name" in props
    assert "file_name" in props


@pytest.mark.asyncio
async def test_fill_docx_template_no_files() -> None:
    state = ExecutionState.create(
        task_id="t1",
        context_id="c1",
        user_id="u1",
        session_id="flow:c1",
        files=[],
    )
    with pytest.raises(ValueError, match="state.files is empty"):
        _ = await fill_docx_template.with_dependencies(_PEER_CLIENTS).run(
            {"variables": {}, "output_original_name": "out.docx"},
            state,
        )


@pytest.mark.asyncio
async def test_fill_docx_template_bad_output_name(tmp_path: Path) -> None:
    p = tmp_path / "t.docx"
    _ = p.write_bytes(b"PK\x03\x04")
    state = ExecutionState.create(
        task_id="t1",
        context_id="c1",
        user_id="u1",
        session_id="flow:c1",
        files=[
            FileRef(
                original_name="t.docx",
                url=str(p),
                content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                file_size=4,
            )
        ],
    )
    with pytest.raises(FileWriteError, match=r"\.docx"):
        _ = await fill_docx_template.with_dependencies(_PEER_CLIENTS).run(
            {
                "variables": {},
                "output_original_name": "bad.txt",
                "file_name": "t.docx",
            },
            state,
        )
