"""Admission and lifetime of server-owned call participants."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import final

from apps.sync.models.call import SyncCall
from apps.sync.services.employee_room import EmployeeRoom
from apps.sync.services.livekit_client import livekit_client
from core.authz.models import AuthzObject
from core.authz.service import AuthzService
from core.billing.service import BillingService
from core.clients.redis_client import RedisClient
from core.config.models import CallsConfig
from core.identity.flow_employee import active_employee, is_flow_employee
from core.models.identity_models import Company, User, UserStatus
from core.utils.background import run_with_log_context
from core.websocket import WsCommandError


def _denied() -> WsCommandError:
    return WsCommandError("forbidden", "Call employee access denied", error_code="forbidden")


@final
class CallEmployeeService:
    def __init__(
        self,
        redis_client: RedisClient,
        calls: CallsConfig,
        billing_service: BillingService,
        authz: AuthzService,
    ) -> None:
        self.redis = redis_client
        self.calls = calls
        self.billing = billing_service
        self.authz = authz
        self.tasks: set[asyncio.Task[None]] = set()

    async def _host(self, call_id: str, company_id: str, user: User) -> tuple[SyncCall, Company]:
        call = await SyncCall.require_call(call_id)
        if (
            call.company_id != company_id
            or call.mode != "sfu"
            or call.status == "ended"
            or call.created_by_user_id != user.user_id
            or user.status != UserStatus.ACTIVE
            or is_flow_employee(user)
            or company_id not in user.companies
            or not await self.authz.can_view(
                AuthzObject.sync_channel(call.channel_id), user_id=user.user_id
            )
        ):
            raise _denied()
        company = await Company.get(company_id)
        if company is None or user.user_id not in company.members:
            raise _denied()
        return call, company

    async def admit(self, call_id: str, company_id: str, user: User, employee_id: str) -> None:
        call, company = await self._host(call_id, company_id, user)
        employee = await User.get(employee_id)
        if employee is None or not active_employee(employee, company) or not call.livekit_room_name:
            raise _denied()
        room = EmployeeRoom(self.redis, call, employee)
        if not await self.redis.set_nx(room.key, room.admission_id, ttl_seconds=20):
            raise WsCommandError("conflict", "Employee already joining", error_code="conflict")
        try:
            token = livekit_client(self.calls, self.billing).employee_token(
                room_name=call.livekit_room_name,
                employee=employee,
                metadata=room.metadata(),
            )
            async with asyncio.timeout(10):
                await room.open(self.calls.livekit_url, token)
        except PermissionError as exc:
            await room.close()
            raise _denied() from exc
        except BaseException:
            await room.close()
            raise
        task = run_with_log_context(room.run(), name="sync.employee.room", background_kind="call")
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)


async def employee_room_lifecycle(
    call_employee_service: CallEmployeeService,
) -> AsyncIterator[None]:
    try:
        yield
    finally:
        tasks = tuple(call_employee_service.tasks)
        for task in tasks:
            _ = task.cancel()
        _ = await asyncio.gather(*tasks, return_exceptions=True)
