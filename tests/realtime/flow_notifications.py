"""Cross-check the private Centrifugo frame against the persisted realtime event."""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from httpx2 import AsyncClient

from core.clients.redis_client import RedisClient
from core.context import require_context, reset_context, set_context
from core.context.job_context import build_job_context
from core.events.contract import PlatformEvent
from core.models.identity_models import Company, User
from core.push.delivery import PushReceipt
from core.push.message import PushOutcome
from core.types import require_json_object
from tests.realtime.centrifugo_ws import CentrifugoWsClient, wait_platform_event


@asynccontextmanager
async def completion_job(
    *, company_id: str, user_id: str, flow_id: str, session_id: str, task_id: str,
) -> AsyncGenerator[str]:
    user = await User.get(user_id)
    company = await Company.get(company_id)
    assert user and company
    job = build_job_context(
        company=company, user=user, host="", trace_id=task_id, session_id=session_id, channel="scheduler",
    )
    job.flow_id = flow_id
    assert job.auth_token
    token = set_context(job)
    try:
        yield job.auth_token
    finally:
        reset_context(token)


async def completion_snapshot(
    socket: CentrifugoWsClient, realtime: AsyncClient, *, denied_token: str, task_id: str,
) -> PlatformEvent:
    job = require_context()
    assert job.active_company and job.auth_token
    flow_id, session_id = job.flow_id, job.session_id
    frame = await wait_platform_event(
        socket, type_="notify/flows/task_completed_received", where={"action_url": f"/flows/{flow_id}/session/{session_id}"},
    )
    assert "delivery" not in frame
    event = PlatformEvent.model_validate(frame)
    assert event.company_id == job.active_company.company_id
    assert require_json_object(event.payload)["data"] == {
        "task_id": task_id, "flow_id": flow_id, "session_id": session_id,
    }
    return await private_snapshot(event, realtime, token=job.auth_token, denied_token=denied_token, user_id=job.user.user_id)


async def private_snapshot(
    event: PlatformEvent, realtime: AsyncClient, *, token: str, denied_token: str, user_id: str,
) -> PlatformEvent:
    assert event.delivery is None
    path = f"/realtime/api/v1/events/{event.event_id}"
    assert denied_token
    denied = await realtime.get(path, headers={"Authorization": f"Bearer {denied_token}"})
    assert denied.status_code == 404
    stored = await realtime.get(path, headers={"Authorization": f"Bearer {token}"})
    assert stored.status_code == 200
    snapshot = PlatformEvent.model_validate_json(stored.content)
    assert snapshot.delivery and snapshot.delivery.user_ids == [user_id]
    assert snapshot.model_copy(update={"delivery": None}) == event
    return snapshot


async def require_provider_acceptance(
    redis: RedisClient, event_id: str, subscription_id: str, *, timeout: float,
) -> None:
    receipt = PushReceipt(event_id, subscription_id)
    async with asyncio.timeout(timeout):
        while (outcome := await receipt.outcome(redis)) is None:
            await asyncio.sleep(.1)
    assert outcome == PushOutcome.ACCEPTED, outcome
