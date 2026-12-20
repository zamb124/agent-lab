from __future__ import annotations

from collections.abc import Mapping

import pytest
from httpx2 import AsyncClient

from core.config import get_settings
from core.files.create_spec import FileCreateSpec
from core.sandbox.guest.models import (
    CodeAgentSourceFile,
)
from core.tracing.models import Span
from tests.files.chunked_upload_helpers import code_agent_source_upload_spec_json
from tests.fixtures.s3 import require_s3_configured
from tests.sandbox.guest.http_helpers import (
    FLOWS_FILES_PREFIX,
    code_agent_headers,
    code_agent_status_files,
    create_code_agent_flow,
    ensure_code_agent_catalog,
    example_echo_cli_bytes,
    rebuild_code_agent,
    upload_code_agent_file,
)

pytestmark = [pytest.mark.asyncio, pytest.mark.timeout(300, func_only=True)]

async def _seed_echo_node(
    flows_client: AsyncClient,
    headers: Mapping[str, str],
    *,
    flow_id: str,
    node_id: str,
    invoke_argv: list[str],
) -> tuple[str, list[CodeAgentSourceFile]]:
    await create_code_agent_flow(
        flows_client,
        headers,
        flow_id=flow_id,
        node_id=node_id,
        invoke_argv=invoke_argv,
    )
    catalog_id = await ensure_code_agent_catalog(
        flows_client, headers, flow_id=flow_id, node_id=node_id
    )
    _ = await upload_code_agent_file(
        flows_client,
        headers,
        flow_id=flow_id,
        node_id=node_id,
        original_name="main.py",
        content=example_echo_cli_bytes(),
    )
    _ = await rebuild_code_agent(
        flows_client, headers, flow_id=flow_id, node_id=node_id, invoke_argv=invoke_argv
    )
    status_catalog_id, files = await code_agent_status_files(
        flows_client, headers, flow_id=flow_id, node_id=node_id
    )
    assert status_catalog_id == catalog_id
    return catalog_id, files


async def test_code_agent_upload_over_source_cap_is_400(
    flows_client_http: AsyncClient,
    office_service: object,
    sandbox_service: object,
    auth_headers_system: dict[str, str],
    unique_id: str,
) -> None:
    _ = office_service, sandbox_service
    require_s3_configured()
    headers = code_agent_headers(auth_headers_system)
    flow_id = f"ca_cap_{unique_id}"
    node_id = "agent"
    await create_code_agent_flow(
        flows_client_http,
        headers,
        flow_id=flow_id,
        node_id=node_id,
        invoke_argv=["python3", "main.py"],
    )
    _ = await ensure_code_agent_catalog(
        flows_client_http, headers, flow_id=flow_id, node_id=node_id
    )
    max_bytes = get_settings().sandbox_guest.max_source_bytes
    spec = FileCreateSpec.model_validate_json(
        code_agent_source_upload_spec_json(flow_id=flow_id, node_id=node_id)
    )
    response = await flows_client_http.post(
        f"{FLOWS_FILES_PREFIX}/uploads",
        headers=headers,
        json={
            "spec": spec.model_dump(mode="json"),
            "original_name": "huge.bin",
            "content_type": "application/octet-stream",
            "file_size": max_bytes + 1,
        },
    )
    assert response.status_code == 400, response.text
    assert "exceeds" in response.text


@pytest.mark.timeout(600, func_only=True)
async def test_code_agent_without_build_steps_uses_no_compute(
    flows_client_http: AsyncClient,
    office_service: object,
    sandbox_service: object,
    auth_headers_system: dict[str, str],
    unique_id: str,
) -> None:
    _ = office_service, sandbox_service
    require_s3_configured()
    headers = code_agent_headers(auth_headers_system)
    flow_id = f"ca_billspan_{unique_id}"
    node_id = "agent"
    invoke_argv = ["python3", "main.py"]
    _ = await _seed_echo_node(
        flows_client_http,
        headers,
        flow_id=flow_id,
        node_id=node_id,
        invoke_argv=invoke_argv,
    )
    digest_again = await rebuild_code_agent(
        flows_client_http,
        headers,
        flow_id=flow_id,
        node_id=node_id,
        invoke_argv=invoke_argv,
    )
    assert len(digest_again) == 64
    spans_after_skip = await Span.list_by_flow_id_desc(
        flow_id, limit=100
    )
    assert all(span.operation_name != "sandbox.compute" for span in spans_after_skip)
