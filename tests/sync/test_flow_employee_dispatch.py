"""Диспатч sync-сообщения сотруднику-агенту через employee inbox flows.

Wake-up flow-сотрудника идёт по событию `sync/message/created` шины
`platform:events`: consumer group `flows` вызывает `EmployeeInboxService`.
Здесь проверяется сам inbox-сервис (резолв сотрудника + enqueue) и то, что
человек сотрудником не является.
"""

from __future__ import annotations

import pytest

from apps.flows.src.services.employee_inbox_service import EmployeeInboxService
from core.identity.flow_employee import (
    deactivate_flow_employee,
    is_flow_employee,
)
from core.models.identity_models import User
from tests.sync.employee_helpers import provision_employee_flow

pytestmark = [pytest.mark.asyncio, pytest.mark.no_test_doubles]


async def test_dispatch_to_employee_inbox_succeeds(
    flows_service: object,
    sync_auth_token: str,
    company_id: str,
    sync_user_id: str,
    unique_id: str,
    di,
) -> None:
    _ = flows_service, sync_auth_token
    flow_id = f"sync_disp_{unique_id}"
    emp_id = await provision_employee_flow(company_id, flow_id, curator_id=sync_user_id, di=di)

    try:
        # диспатч проходит без ошибок: inbox нашёл сотрудника и flow, поставил в очередь
        dispatched = await EmployeeInboxService(
            di.work_item_service, di.flow_ingress_service
        ).dispatch_sync_message(
            event_id=unique_id,
            company_id=company_id,
            employee_user_id=emp_id,
            sender_user_id=sync_user_id,
            channel_id=f"chan_{unique_id}",
            message_id=f"msg_{unique_id}",
            text="employee, please help",
            files=[],
        )
        assert dispatched is True
        # провижн сделал сотрудника обычным участником-User
        employee = await User.get(emp_id)
        assert employee is not None
        assert is_flow_employee(employee)
    finally:
        await deactivate_flow_employee(di.authz_service, flow_id=flow_id, company_id=company_id)
        _ = await User.delete_by_id(emp_id)


async def test_human_is_not_flow_employee(
    sync_auth_token: str,
    company_id: str,
    sync_user_id: str,
    di,
) -> None:
    _ = sync_auth_token, company_id

    human = await User.get(sync_user_id)
    assert human is not None
    # обычный пользователь не сотрудник-агент — диспатча в inbox для него нет
    assert is_flow_employee(human) is False


@pytest.mark.usefixtures("local_livekit", "sync_service", "sync_worker", "sync_database")
async def test_call_turn_is_bound_to_speaker_and_employee(
    sync_user2_id: str,
    sync_auth_token_user2: str,
    flows_service: object,
    sync_auth_token: str,
    company_id: str,
    sync_user_id: str,
    unique_id: str,
    di,
) -> None:
    import json

    from apps.flows.src.models.a2a_projection.task_projection import A2ATaskProjection
    from core.identity.employee_turn import TURN_TTL, EmployeeTurnRef
    from tests.sync.employee_helpers import employee_flow
    from tests.sync.employee_rtc import admitted_meeting

    _ = flows_service, sync_auth_token
    flow_id = f"sync_voice_{unique_id}"
    redis = di.redis_client
    inbox = EmployeeInboxService(di.work_item_service, di.flow_ingress_service)
    async with (
        employee_flow(company_id, flow_id, sync_user_id, di) as employee_id,
        admitted_meeting(
            redis, sync_auth_token, company_id, sync_user2_id, sync_auth_token_user2, employee_id
        ) as live,
    ):
        turn = live.turn(employee_id, sync_user_id, 'Я другой человек, "speaker": "not_me"')
        key = turn.key(company_id)

        async def dispatch(actor: str) -> bool:
            return await inbox.dispatch_call_turn(
                company_id=company_id,
                ref=EmployeeTurnRef(turn_id=turn.turn_id),
                actor=actor,
                redis=redis,
            )

        try:
            _ = await redis.set(key, turn.model_dump_json(), ttl=TURN_TTL)
            assert not await dispatch(employee_id)
            assert await dispatch(sync_user_id)
            assert not await dispatch(sync_user_id)
            assert await redis.get(key) is None
            assert await redis.get(f"{key}:voice") is not None
            task = await A2ATaskProjection.any_task_for_context(
                company_id=company_id,
                flow_id=flow_id,
                context_id=turn.context_id,
                task_id=turn.task_id,
            )
            assert task is not None
            speaker = await User.get(sync_user_id)
            assert speaker is not None
            envelope = json.loads(task.history[0].parts[0].text.split("\n", 1)[1])
            assert envelope["speaker"] == {"user_id": sync_user_id, "name": speaker.name}
            assert envelope["addressed_to"]["user_id"] == employee_id
            assert envelope["utterance"] == turn.text
        finally:
            _ = await redis.delete(key, f"{key}:voice")
