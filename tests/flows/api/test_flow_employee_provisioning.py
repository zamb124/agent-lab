"""Provisioning сотрудника-агента через Flows API (create/update/delete).

Реальный HTTP через `client` (auth system), состояние — через flows `di`.
"""

from __future__ import annotations

import pytest

from core.identity.flow_employee import flow_employee_user_id, is_flow_employee
from core.models.identity_models import Company, User, UserStatus
from core.utils.tokens import get_token_service
from tests.fixtures.ai_provider_defaults import make_test_company
from tests.fixtures.auth import set_test_company_member_roles

pytestmark = pytest.mark.asyncio

_NODES = {"main": {"node_type": "llm_node", "prompt": "hi"}}


def _create_body(flow_id: str, *, employee: dict | None = None) -> dict:
    body = {
        "flow_id": flow_id,
        "name": "Employee Flow",
        "entry": "main",
        "nodes": _NODES,
        "edges": [],
    }
    if employee is not None:
        body["employee"] = employee
    return body


async def test_create_with_employee_provisions_user(client, di, unique_id, system_user_id):
    flow_id = f"emp_prov_{unique_id}"
    resp = await client.post(
        "/flows/api/v1/flows/",
        json=_create_body(
            flow_id,
            employee={
                "enabled": True,
                "roles": ["member"],
                "curator_user_ids": [system_user_id],
            },
        ),
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["employee"]["enabled"] is True

    emp_id = flow_employee_user_id(flow_id)
    user = await User.get(emp_id)
    assert user is not None
    assert is_flow_employee(user)
    assert user.status == UserStatus.ACTIVE
    assert "member" in user.companies["system"]

    company = await Company.get("system")
    assert company is not None
    assert emp_id in company.members

    await client.delete(f"/flows/api/v1/flows/{flow_id}")
    company_after = await Company.get("system")
    assert company_after is not None
    assert emp_id not in company_after.members
    user_after = await User.get(emp_id)
    assert user_after is not None
    assert user_after.status == UserStatus.INACTIVE


async def test_employee_avatar_follows_flow_images(client, unique_id, system_user_id):
    flow_id = f"emp_image_{unique_id}"
    cover = "https://example.com/cover.jpg"
    portrait = "https://example.com/portrait.jpg"
    employee = {"enabled": True, "roles": ["member"], "curator_user_ids": [system_user_id]}
    body = _create_body(flow_id, employee=employee)
    path = f"/flows/api/v1/flows/{flow_id}"
    response = await client.post(
        "/flows/api/v1/flows/", json={**body, "store_card_image_url": cover}
    )
    assert response.status_code == 200, response.text
    emp_id = flow_employee_user_id(flow_id)
    try:
        user = await User.get(emp_id)
        assert user and user.avatar_url == cover
        for avatar, image, expected in (
            (portrait, cover, portrait),
            (None, cover, cover),
            (None, None, None),
        ):
            response = await client.put(
                path,
                json={
                    **body,
                    "employee": {**employee, "avatar_url": avatar},
                    "store_card_image_url": image,
                    "base_version": response.json()["version"],
                },
            )
            assert response.status_code == 200, response.text
            user = await User.get(emp_id)
            assert user and user.avatar_url == expected
    finally:
        await client.delete(path)


async def test_update_toggles_employee(client, di, unique_id, system_user_id):
    flow_id = f"emp_toggle_{unique_id}"
    emp_id = flow_employee_user_id(flow_id)

    create = await client.post("/flows/api/v1/flows/", json=_create_body(flow_id))
    assert create.status_code == 200
    version = create.json()["version"]

    # включаем employee
    on = await client.put(
        f"/flows/api/v1/flows/{flow_id}",
        json={
            **_create_body(
                flow_id,
                employee={
                    "enabled": True,
                    "roles": ["member", "flow_operator"],
                    "curator_user_ids": [system_user_id],
                    "avatar_url": "https://example.com/a.png",
                },
            ),
            "base_version": version,
        },
    )
    assert on.status_code == 200
    version = on.json()["version"]
    user = await User.get(emp_id)
    assert user is not None and user.status == UserStatus.ACTIVE
    assert user.avatar_url == "https://example.com/a.png"
    assert set(user.companies["system"]) == {"member", "flow_operator"}

    # выключаем
    off = await client.put(
        f"/flows/api/v1/flows/{flow_id}",
        json={**_create_body(flow_id), "base_version": version},
    )
    assert off.status_code == 200
    user_off = await User.get(emp_id)
    assert user_off is not None and user_off.status == UserStatus.INACTIVE

    await client.delete(f"/flows/api/v1/flows/{flow_id}")


async def test_create_employee_enabled_without_roles_422(client, unique_id, system_user_id):
    flow_id = f"emp_invalid_{unique_id}"
    resp = await client.post(
        "/flows/api/v1/flows/",
        json=_create_body(
            flow_id,
            employee={"enabled": True, "roles": [], "curator_user_ids": [system_user_id]},
        ),
    )
    assert resp.status_code == 422, resp.text


async def test_create_employee_enabled_without_curators_422(client, unique_id):
    flow_id = f"emp_invalid2_{unique_id}"
    resp = await client.post(
        "/flows/api/v1/flows/",
        json=_create_body(
            flow_id,
            employee={"enabled": True, "roles": ["member"], "curator_user_ids": []},
        ),
    )
    assert resp.status_code == 422, resp.text


async def test_employee_not_visible_in_other_company_members(
    client,
    frontend_client,
    di,
    unique_id,
    auth_headers_company2,
):
    company_id = f"emp_iso_co_{unique_id}"
    owner_id = f"emp_iso_owner_{unique_id}"
    flow_id = f"emp_iso_{unique_id}"
    emp_id = flow_employee_user_id(flow_id)

    await User.set(
        User(
            user_id=owner_id,
            name="Employee Iso Owner",
            companies={company_id: ["owner", "admin"]},
            active_company_id=company_id,
        )
    )
    await Company.set(
        make_test_company(
            company_id=company_id,
            name=f"Employee iso {unique_id}",
            owner_user_id=owner_id,
            members={owner_id: ["owner", "admin"]},
        )
    )
    await set_test_company_member_roles(
        di.authz_service,
        company_id=company_id,
        user_id=owner_id,
        roles=["owner", "admin"],
    )
    owner_headers = {
        "Authorization": (
            "Bearer "
            + get_token_service().create_token(
                owner_id, company_id=company_id, roles=["owner", "admin"]
            )
        )
    }

    create = await client.post(
        "/flows/api/v1/flows/",
        json=_create_body(
            flow_id,
            employee={
                "enabled": True,
                "roles": ["member"],
                "curator_user_ids": [owner_id],
            },
        ),
        headers=owner_headers,
    )
    assert create.status_code == 200, create.text
    try:
        home_members = await frontend_client.get(
            "/frontend/api/team/members",
            headers=owner_headers,
        )
        assert home_members.status_code == 200
        assert emp_id in {m["user_id"] for m in home_members.json()["items"]}

        other_members = await frontend_client.get(
            "/frontend/api/team/members",
            headers=auth_headers_company2,
        )
        assert other_members.status_code == 200
        assert emp_id not in {m["user_id"] for m in other_members.json()["items"]}
    finally:
        await client.delete(f"/flows/api/v1/flows/{flow_id}", headers=owner_headers)
