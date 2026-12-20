"""A redelivery must neither notify a second time nor expose the session to a colleague."""

import asyncio

import pytest
from httpx2 import AsyncClient

from apps.flows.src.tasks.scheduled_tasks import notify_scheduled_completion
from core.realtime.submit import submit_platform_event
from core.types import require_json_object
from core.utils.tokens import get_token_service
from tests.realtime.centrifugo_ws import assert_no_platform_event, connect_centrifugo
from tests.realtime.flow_notifications import completion_job, completion_snapshot


@pytest.mark.asyncio
@pytest.mark.real_taskiq
@pytest.mark.timeout(60)
async def test_scheduled_completion_is_private_and_idempotent(
    realtime_client_http: AsyncClient, auth_token_company2: str, auth_token_company2_user2: str, unique_id: str,
) -> None:
    identity = get_token_service().validate_token(auth_token_company2)
    assert identity and identity.company_id
    flow_id = f"flow_{unique_id}"
    session_id = f"{flow_id}:chat_{unique_id}"
    async with completion_job(
        company_id=identity.company_id, user_id=identity.user_id, flow_id=flow_id, session_id=session_id, task_id=unique_id,
    ) as auth_token, connect_centrifugo(auth_token) as owner, connect_centrifugo(auth_token_company2_user2) as other:
        await notify_scheduled_completion(
            flow_id=flow_id, session_id=session_id, task_id=unique_id,
            initiator_user_id=identity.user_id, response="Г" * 100 + "скрытый остаток",
        )
        event = await completion_snapshot(
            owner, realtime_client_http, denied_token=auth_token_company2_user2, task_id=unique_id,
        )
        payload = require_json_object(event.payload)
        assert payload["message"] == "Г" * 100 + "..."
        assert payload["presentation"] == {
            "image_url": None, "countdown_until": None, "timer_id": None, "timer_revision": None, "end_timer": False,
        }
        assert await submit_platform_event(event) == event
        _ = await asyncio.gather(*(
            assert_no_platform_event(socket, type_=event.type, where={"action_url": payload["action_url"]})
            for socket in (owner, other)
        ))
