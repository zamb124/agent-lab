"""Список, карточка и изменение закрытого графа должны согласоваться с OpenFGA."""

from collections.abc import AsyncIterator

import pytest
from httpx2 import AsyncClient

from apps.flows.di import FlowsDi
from apps.flows.src.models import FlowConfig
from apps.flows.src.models.flow_api import FlowResponse
from apps.flows.src.state.interrupt import HandoffInterrupt
from core.authz.errors import AuthzDenied
from core.authz.models import AuthzObject
from core.authz.service import AuthzService
from core.types import parse_json_object, require_json_array, require_json_object
from tests.fixtures.auth import (
    Principal,
    service_client_asgi_auth_context,
    temporary_company_context,
)
from tests.fixtures.flow_graphs import dialog_graph
from tests.flows._flow_groups import assert_flow_group_access, temporary_flow_groups
from tests.flows._flow_versions import FLOWS

pytestmark = [pytest.mark.asyncio, pytest.mark.no_test_doubles, pytest.mark.no_service_client_patch]


@pytest.fixture
async def restricted_flow(
    di: FlowsDi, unique_id: str, auth_token_system: str
) -> AsyncIterator[FlowConfig]:
    """Оба проверяемых пользователя отличны от владельца закрытого графа."""
    company_id = Principal(auth_token_system).company_id
    flow_id = f"http_authz_{unique_id}"
    with temporary_company_context(company_id):
        config = FlowConfig.model_validate(
            {
                **dialog_graph(flow_id=flow_id, name="Restricted"),
                "permission": [f"http-readers-{unique_id}"],
                "branches": {"review": {"name": "Review"}},
            }
        )
        _ = await FlowConfig.create_version(config)
    try:
        await di.flow_access_service.sync_flow_saved(
            config, company_id=company_id, owner_user_id=f"owner_{unique_id}"
        )
        yield config
    finally:
        await di.flow_access_service.sync_flow_deleted(
            flow_id, company_id=company_id, branch_ids=list(config.branches)
        )
        with temporary_company_context(company_id):
            _ = await FlowConfig.delete_by_flow_id(flow_id)


async def _check_access(
    client: AsyncClient,
    authz: AuthzService,
    actor: Principal,
    flow: FlowConfig,
    *,
    visible: bool,
    editable: bool,
) -> None:
    obj = AuthzObject.flow(flow.flow_id, company_id=flow.company_id)
    assert await authz.can_view(obj, user_id=actor.user_id) is visible
    assert await authz.can_edit(obj, user_id=actor.user_id) is editable
    listed = await client.get(FLOWS, headers=actor.headers)
    assert listed.status_code == 200
    items = require_json_array(parse_json_object(listed.content)["items"])
    ids = [require_json_object(item)["flow_id"] for item in items]
    assert ids.count(flow.flow_id) == int(visible)
    path = FLOWS + flow.flow_id
    expected_status = 200 if visible else 403
    history = await client.get(f"{path}/versions", headers=actor.headers)
    assert history.status_code == expected_status
    if visible:
        assert history.json()["items"] == [flow.version]
    for url in (path, f"{path}/versions/{flow.version}"):
        response = await client.get(url, headers=actor.headers)
        assert response.status_code == expected_status
        if visible:
            card = FlowResponse.model_validate_json(response.content)
            assert (card.flow_id, card.version, card.name) == (
                flow.flow_id,
                flow.version,
                flow.name,
            )


async def test_restricted_flow_hidden_from_member_without_group(
    flows_client_http: AsyncClient,
    frontend_client_http: AsyncClient,
    di: FlowsDi,
    restricted_flow: FlowConfig,
    auth_token_system: str,
    auth_token_system_user2: str,
) -> None:
    """Один участник с одной сессией до выдачи, с правом чтения и после отзыва."""
    member = Principal(auth_token_system_user2)
    authz = di.authz_service
    admin = Principal(auth_token_system)
    obj = AuthzObject.flow(restricted_flow.flow_id, company_id=member.company_id)
    orchestrator = di.node_constructor.handoff_orchestrator_service
    branch = AuthzObject.flow_branch(restricted_flow.flow_id, "review", company_id=member.company_id)
    targets = (
        HandoffInterrupt(
            target_flow_id=restricted_flow.flow_id, target_name="Review", question="Review?",
            target_branch_id="review",
        ),
        HandoffInterrupt(
            target_kind="external", remote_flow_id=restricted_flow.flow_id,
            target_flow_id="review-agent", target_name="Review", question="Review?",
        ),
    )

    async def check(visible: bool) -> None:
        assert await authz.can_view(branch, user_id=member.user_id) is visible
        with service_client_asgi_auth_context(member.headers):
            for handoff in targets:
                if visible:
                    target = await orchestrator.validate_handoff_target(handoff)
                    assert target.target_name == restricted_flow.name
                else:
                    with pytest.raises(AuthzDenied):
                        _ = await orchestrator.validate_handoff_target(handoff)
        await _check_access(
            flows_client_http, authz, member, restricted_flow, visible=visible, editable=False
        )
        await assert_flow_group_access(
            frontend_client_http, admin=admin, member=member, obj=obj, visible=visible
        )

    await check(False)
    async with temporary_flow_groups(authz, member, restricted_flow.permission):
        await check(True)
        mutate = await flows_client_http.patch(
            f"{FLOWS}{restricted_flow.flow_id}/metadata",
            headers=member.headers,
            json={"sticky_notes": []},
        )
        assert mutate.status_code == 403
        rollback = await flows_client_http.post(
            f"{FLOWS}{restricted_flow.flow_id}/versions/{restricted_flow.version}/rollback",
            headers=member.headers,
        )
        assert rollback.status_code == 403
    await check(False)


async def test_restricted_flow_visible_to_platform_admin_via_fga(
    flows_client_http: AsyncClient,
    di: FlowsDi,
    restricted_flow: FlowConfig,
    auth_token_system: str,
    auth_token_system_user2: str,
) -> None:
    for actor, allowed in (
        (Principal(auth_token_system_user2), False),
        (Principal(auth_token_system), True),
    ):
        await _check_access(
            flows_client_http,
            di.authz_service,
            actor,
            restricted_flow,
            visible=allowed,
            editable=allowed,
        )
