"""Builtin sync-тулы сотрудника-агента (`apps/flows/tools/sync/sync_tools.py`).

Сотрудник действует от собственного имени: ServiceClient шлёт signed internal
headers с его user_id, sync применяет обычный ACL канала. Реальные sync+flows.
"""

from __future__ import annotations

from contextlib import contextmanager

import pytest
from httpx2 import AsyncClient

from apps.flows.src.tools.decorator import FunctionTool
from apps.flows.tools.builtin_catalog import builtin_tools
from core.clients.sandbox_client import SandboxClient
from core.clients.service_client import ServiceClient, ServiceClientError
from core.context import clear_context, get_context, set_context
from core.context.job_context import build_job_context
from core.identity.flow_employee import ensure_flow_employee, flow_employee_user_id
from core.identity.runtime_users import ensure_persisted_runtime_user
from core.models.identity_models import Company, User
from tests.flows.fixtures.state import workflow_state
from tests.sync.api._helpers import seed_namespace_via_repo

pytestmark = pytest.mark.asyncio

_SYNC_BASE = "http://127.0.0.1:9005"


def _sync(tool: FunctionTool) -> FunctionTool:
    return tool.with_dependencies((SandboxClient(ServiceClient()),))


@contextmanager
def _employee_context(employee_user: User, company):
    previous = get_context()
    employee_ctx = build_job_context(
        company=company,
        user=employee_user,
        host="",
        trace_id="sync-tools-test",
        session_id="s",
        channel="a2a",
    )
    set_context(employee_ctx)
    try:
        yield
    finally:
        if previous is None:
            clear_context()
        else:
            set_context(previous)


async def test_sync_send_and_list_as_member(
    app, flows_service, sync_service, frontend_di, auth_token_system, unique_id
):
    _ = flows_service, sync_service, auth_token_system
    flow_id = f"synctool_{unique_id}"
    company = await Company.get("system")
    assert company is not None
    employee = await ensure_flow_employee(
        frontend_di.authz_service,
        flow_id=flow_id,
        company_id="system",
        name="Sync Tool Worker",
        roles=["member"],
        curator_user_ids=["system"],
    )
    emp_id = flow_employee_user_id(flow_id)
    assert emp_id == employee.user_id
    namespace = f"ns_{unique_id}_st"
    await seed_namespace_via_repo(frontend_di, "system", namespace)
    headers = {"Authorization": f"Bearer {auth_token_system}"}

    async with AsyncClient(base_url=_SYNC_BASE, timeout=60.0) as http:
        cr = await http.post(
            "/sync/api/v1/channels/",
            headers=headers,
            json={"namespace": namespace, "type": "topic", "name": "st_ch", "is_private": False},
        )
        assert cr.status_code == 201, cr.text
        channel_id = cr.json()["channel_id"]
        mr = await http.post(
            f"/sync/api/v1/channels/{channel_id}/members",
            headers=headers,
            json={"user_id": emp_id, "role": "member"},
        )
        assert mr.status_code in (200, 201), mr.text

    with _employee_context(employee, company):
        sent = await _sync(builtin_tools()["sync_send_message"]).run(
            {"channel_id": channel_id, "text": f"hello from employee {unique_id}"},
            workflow_state(
                flow_id=f"flow_{unique_id}", unique_id=unique_id, user_id=employee.user_id
            ),
        )
        assert sent["channel_id"] == channel_id
        assert sent["message_id"]

        listed = await _sync(builtin_tools()["sync_list_messages"]).run(
            {"channel_id": channel_id, "limit": 20},
            workflow_state(
                flow_id=f"flow_{unique_id}", unique_id=unique_id, user_id=employee.user_id
            ),
        )
        assert listed["channel_id"] == channel_id
        assert listed["count"] >= 1


async def test_sync_send_non_member_denied(
    app, flows_service, sync_service, auth_token_system, unique_id, frontend_di
):
    _ = flows_service, sync_service
    emp_id = f"flow_employee_denied_{unique_id}"
    namespace = f"ns_{unique_id}_dn"
    await seed_namespace_via_repo(frontend_di, "system", namespace)
    headers = {"Authorization": f"Bearer {auth_token_system}"}

    async with AsyncClient(base_url=_SYNC_BASE, timeout=60.0) as http:
        cr = await http.post(
            "/sync/api/v1/channels/",
            headers=headers,
            json={"namespace": namespace, "type": "topic", "name": "dn_ch", "is_private": True},
        )
        assert cr.status_code == 201, cr.text
        channel_id = cr.json()["channel_id"]

    company = await Company.get("system")
    assert company is not None
    outsider = await ensure_persisted_runtime_user(
        frontend_di.authz_service,
        user_id=emp_id,
        company_id="system",
        name="Denied Worker",
        roles=["member"],
    )
    with _employee_context(outsider, company):
        with pytest.raises(ServiceClientError):
            await _sync(builtin_tools()["sync_send_message"]).run(
                {"channel_id": channel_id, "text": "should be denied"},
                workflow_state(
                    flow_id=f"flow_{unique_id}", unique_id=unique_id, user_id=outsider.user_id
                ),
            )
