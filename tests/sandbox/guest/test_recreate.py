from __future__ import annotations

import pytest
from httpx2 import AsyncClient

from apps.sandbox.di import SandboxDi
from apps.sandbox.guest.services.farm_service import GuestFarmService
from apps.sandbox.guest.services.identity import guest_identity_scope
from apps.sandbox.guest.services.lease_store import GuestLeaseStore
from core.clients.files_client import FilesClient
from core.models.identity_models import Company, User
from core.sandbox.guest.models import GuestInvokeKind, GuestLanguage
from tests.fixtures.s3 import require_s3_configured
from tests.sandbox.guest.http_helpers import (
    code_agent_headers,
    code_agent_status_files,
    create_code_agent_flow,
    ensure_code_agent_catalog,
    example_main_py_bytes,
    guest_ensure_lease_request,
    rebuild_code_agent,
    upload_code_agent_file,
)


@pytest.mark.asyncio
@pytest.mark.timeout(120, func_only=True)
async def test_lease_recreate_when_slots_empty(
    flows_client_http: AsyncClient,
    office_service: object,
    sandbox_service: object,
    sandbox_di: SandboxDi,
    guest_farm_service: tuple[GuestFarmService, list[tuple[str, str]]],
    auth_headers_system: dict[str, str],
    system_user_id: str,
    unique_id: str,
) -> None:
    _ = office_service, sandbox_service
    require_s3_configured()
    farm, held = guest_farm_service
    headers = code_agent_headers(auth_headers_system)
    flow_id = f"ca_recreate_{unique_id}"
    node_id = "agent"
    invoke_argv = ["python3", "main.py"]
    await create_code_agent_flow(
        flows_client_http,
        headers,
        flow_id=flow_id,
        node_id=node_id,
        invoke_argv=invoke_argv,
    )
    catalog_id = await ensure_code_agent_catalog(
        flows_client_http, headers, flow_id=flow_id, node_id=node_id
    )
    _ = await upload_code_agent_file(
        flows_client_http,
        headers,
        flow_id=flow_id,
        node_id=node_id,
        original_name="main.py",
        content=example_main_py_bytes(),
    )
    digest = await rebuild_code_agent(
        flows_client_http,
        headers,
        flow_id=flow_id,
        node_id=node_id,
        invoke_argv=invoke_argv,
    )
    status_catalog_id, files = await code_agent_status_files(
        flows_client_http, headers, flow_id=flow_id, node_id=node_id
    )
    assert status_catalog_id == catalog_id
    user = await User.get(system_user_id)
    company = await Company.get("system")
    if user is None:
        raise RuntimeError("system user required")
    if company is None:
        raise RuntimeError("system company required")
    body = guest_ensure_lease_request(
        flow_id=flow_id,
        node_id=node_id,
        company_id=company.company_id,
        user_id=user.user_id,
        catalog_id=catalog_id,
        files=files,
        unique_id=unique_id,
        invoke_argv=invoke_argv,
        language=GuestLanguage.PYTHON,
        invoke_kind=GuestInvokeKind.CLI,
    )
    held.append((flow_id, node_id))
    async with guest_identity_scope(user=user, company=company):
        first = await farm.ensure_lease(body)
        assert first.image_digest == digest
        replica = GuestFarmService(
            lease_store=GuestLeaseStore(sandbox_di.redis_client, farm.farm_config),
            files_client=FilesClient(sandbox_di.service_client, service="office"),
            farm=farm.farm_config,
            billing_service=sandbox_di.billing_service,
        )
        second = await replica.ensure_lease(body)
    assert second.guest_lease_id == first.guest_lease_id
    assert second.image_digest == first.image_digest
    assert second.a2a_url != first.a2a_url
