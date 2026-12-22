"""Тесты встроенного tool create_file."""

from __future__ import annotations

import pytest

from apps.flows.tools.files.files import create_file
from core.clients.sandbox_client import SandboxClient
from core.clients.service_client import ServiceClient
from core.files.writer import FileWriteError
from core.types import require_json_object
from tests.flows.fixtures.state import workflow_state

_PEER_CLIENTS = (SandboxClient(ServiceClient()),)


def test_create_file_tool_metadata() -> None:
    assert create_file.name == "create_file"
    params = create_file.parameters
    props = require_json_object(params.get("properties", {}), "create_file.parameters.properties")
    assert "content" in props
    assert "original_name" in props


@pytest.mark.asyncio
async def test_create_file_rejects_name_without_extension_before_upload() -> None:
    state = workflow_state(flow_id="flow", task_id="t1", context_id="c1", user_id="system")
    with pytest.raises(FileWriteError, match="file extension"):
        _ = await create_file.with_dependencies(_PEER_CLIENTS).run(
            {"content": "report", "original_name": "report", "content_mode": "raw"},
            state,
        )
