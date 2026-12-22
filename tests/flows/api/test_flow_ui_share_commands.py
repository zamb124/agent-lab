"""Prod-like: live Flow UI shares — REST и `op_*` один handler."""

from __future__ import annotations

import pytest
from httpx2 import AsyncClient

from apps.flows.di import FlowsDi
from apps.flows.realtime.flow_ui_share_operations import (
    op_flows_flow_ui_shares_create,
    op_flows_flow_ui_shares_list,
    op_flows_flow_ui_shares_remove,
)
from core.models.flow_ui_share import (
    FlowUIShareCreatePayload,
    FlowUIShareGrantIdPayload,
    FlowUIShareListPayload,
)
from core.websocket import WsCommandError
from tests.fixtures.auth import system_scope
from tests.flows.fixtures.shares import SHARES, ShareFlow

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.timeout(60),
    pytest.mark.no_test_doubles,
    pytest.mark.no_service_client_patch,
]


async def test_flow_ui_shares_create_list_remove_rest_match_op(
    client: AsyncClient,
    di: FlowsDi,
    system_user_id: str,
    share_session: ShareFlow,
) -> None:
    flow_id, context_id = share_session
    created = await share_session.create(client, redacted_paths=["/secret"])
    grant_id = created.grant.grant_id
    list_payload = FlowUIShareListPayload(flow_id=flow_id, context_id=context_id)

    listed = await client.get(SHARES, params={"flow_id": flow_id, "context_id": context_id})
    assert listed.status_code == 200, listed.text
    with system_scope(system_user_id) as user:
        op_listed = await op_flows_flow_ui_shares_list(
            list_payload, user=user, di=di
        )
    assert listed.json() == op_listed.model_dump(mode="json")
    assert listed.json()["items"][0]["grant_id"] == grant_id
    assert created.grant.model_dump(mode="json") == listed.json()["items"][0]

    revoked = await client.delete(f"{SHARES}/{grant_id}")
    assert revoked.status_code == 200, revoked.text
    assert revoked.json() == {"status": "deleted", "grant_id": grant_id}
    with system_scope(system_user_id) as user:
        with pytest.raises(WsCommandError) as raised:
            await op_flows_flow_ui_shares_remove(
                FlowUIShareGrantIdPayload(grant_id=grant_id),
                user=user,
                di=di,
            )
    assert raised.value.code == "not_found"


async def test_flow_ui_shares_create_missing_session_rest_match_op(
    client: AsyncClient,
    di: FlowsDi,
    system_user_id: str,
    share_flow: ShareFlow,
) -> None:
    flow_id, context_id = share_flow
    await share_flow.assert_missing_session(client)
    with system_scope(system_user_id) as user:
        with pytest.raises(WsCommandError) as raised:
            await op_flows_flow_ui_shares_create(
                FlowUIShareCreatePayload(
                    flow_id=flow_id,
                    context_id=context_id,
                    public_host="linnex.io",
                ),
                user=user,
                di=di,
            )
    assert raised.value.code == "conflict"


async def test_flow_ui_shares_create_without_host_is_invalid(
    di: FlowsDi,
    system_user_id: str,
    share_session: ShareFlow,
) -> None:
    flow_id, context_id = share_session
    with system_scope(system_user_id) as user:
        with pytest.raises(WsCommandError) as raised:
            await op_flows_flow_ui_shares_create(
                FlowUIShareCreatePayload(
                    flow_id=flow_id,
                    context_id=context_id,
                    public_host="",
                ),
                user=user,
                di=di,
            )
    assert raised.value.code == "ws_invalid_payload"
