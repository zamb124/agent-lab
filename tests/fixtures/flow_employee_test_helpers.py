"""Provision flow-сотрудника в shared/flows БД для интеграционных тестов."""

from __future__ import annotations

from httpx2 import AsyncClient

from apps.flows.di import FlowsDi
from apps.flows.src.models import Edge, FlowConfig, FlowEmployeeConfig
from core.identity.flow_employee import (
    deactivate_flow_employee,
    ensure_flow_employee,
    flow_employee_user_id,
)
from core.models.identity_models import User
from tests.fixtures.flow_graphs import dialog_graph


async def provision_flow_employee_for_tests(
    *,
    di: FlowsDi,
    flow_id: str,
    curator_user_id: str,
    company_id: str = "system",
) -> str:
    """Сидит минимальный flow + сотрудника; возвращает ``flow_employee_user_id``."""
    flow_config = FlowConfig(
        flow_id=flow_id,
        name=f"Test flow {flow_id}",
        entry="main",
        nodes={
            "main": {
                "node_type": "code",
                "code": "async def run(args, state):\n    return state",
            }
        },
        edges=[Edge(from_node="main", to_node=None)],
        employee=FlowEmployeeConfig(
            enabled=True,
            roles=["member"],
            curator_user_ids=[curator_user_id],
        ),
    )
    _ = await FlowConfig.create_version(flow_config)
    await di.flow_access_service.sync_flow_saved(
        flow_config,
        company_id=company_id,
        owner_user_id=curator_user_id,
    )
    _ = await ensure_flow_employee(
        di.authz_service,
        flow_id=flow_id,
        company_id=company_id,
        name=f"AI Worker {flow_id}",
        roles=["member"],
        curator_user_ids=[curator_user_id],
    )
    return flow_employee_user_id(flow_id)


async def cleanup_flow_employee_for_tests(
    *,
    di: FlowsDi,
    flow_id: str,
    company_id: str = "system",
) -> None:
    await deactivate_flow_employee(di.authz_service, flow_id=flow_id, company_id=company_id)
    emp_id = flow_employee_user_id(flow_id)
    _ = await User.delete_by_id(emp_id)
    await di.flow_access_service.sync_flow_deleted(flow_id, company_id=company_id, branch_ids=[])
    _ = await FlowConfig.delete_by_flow_id(flow_id)


__all__ = [
    "cleanup_flow_employee_for_tests",
    "provision_flow_employee_for_tests",
    "provision_inbox_employee",
]


async def provision_inbox_employee(client: AsyncClient, flow_id: str, curator_id: str) -> None:
    resp = await client.post(
        "/flows/api/v1/flows/",
        json={
            **dialog_graph(flow_id=flow_id, name="Inbox Employee"),
            "employee": {
                "enabled": True,
                "roles": ["member"],
                "curator_user_ids": [curator_id],
            },
        },
    )
    assert resp.status_code == 200, resp.text
