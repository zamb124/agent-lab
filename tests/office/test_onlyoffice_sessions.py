"""Регрессии совместной комнаты OnlyOffice на настоящем Redis."""

import asyncio
from uuid import uuid4

import pytest
from httpx2 import AsyncClient

from apps.office.di import OfficeDi
from apps.office.realtime.operations import wait_for_file_change_after_forcesave
from apps.office.services.onlyoffice_sessions import OnlyOfficeSessions
from core.websocket import WsCommandError
from tests.office.access_helpers import create_private_catalog, upload_txt_document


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


@pytest.mark.asyncio
async def test_force_save_requires_persisted_change(
    office_di: OfficeDi, office_client: AsyncClient, auth_headers_system: dict[str, str], unique_id: str,
) -> None:
    catalog = await create_private_catalog(office_client, auth_headers_system, unique_id)
    key = await upload_txt_document(office_client, auth_headers_system, catalog_id=catalog, title="Проверка")
    meta = await office_di.files_service.get_optional(key)
    assert meta is not None
    with pytest.raises(WsCommandError, match="Timed out") as conflict:
        _ = await wait_for_file_change_after_forcesave(
            di=office_di, file_id=key, previous_checksum=meta.checksum,
            previous_file_size=meta.file_size, max_iterations=1,
        )
    assert conflict.value.code == "conflict"
    saved = await wait_for_file_change_after_forcesave(
        di=office_di, file_id=key, previous_checksum="prior", previous_file_size=meta.file_size, max_iterations=1,
    )
    assert saved.file_id == key and saved.checksum == meta.checksum
