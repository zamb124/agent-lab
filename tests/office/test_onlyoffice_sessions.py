"""Регрессии совместной комнаты OnlyOffice на настоящем Redis."""

import asyncio
from uuid import uuid4

import pytest

from apps.office.di import OfficeDi
from apps.office.services.onlyoffice_sessions import OnlyOfficeSessions


@pytest.mark.asyncio
async def test_room_rotation(office_di: OfficeDi) -> None:
    await verify_room_rotation(office_di.onlyoffice_sessions)


async def verify_room_rotation(rooms: OnlyOfficeSessions) -> None:
    file_id = uuid4().hex
    first, second = await asyncio.gather(rooms.join(file_id, "v1"), rooms.join(file_id, "v1"))
    assert first == second
    await rooms.checkpoint(file_id, first, "v2")
    assert await rooms.join(file_id, "v2") == second
    assert not await rooms.current(file_id, first, "v1")
    replaced = await rooms.join(file_id, "v3")
    assert replaced != first
    await rooms.finish(file_id, first)
    with pytest.raises(RuntimeError, match="room changed"):
        await rooms.checkpoint(file_id, first, "v4")
    assert await rooms.current(file_id, replaced, "v3")
    await rooms.finish(file_id, replaced)
    assert not await rooms.current(file_id, replaced, "v3")
