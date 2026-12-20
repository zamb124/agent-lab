"""Платформенная встреча календаря требует server.platform_public_base_url."""

from datetime import UTC, datetime, timedelta
from typing import Unpack, override

import pytest

from apps.flows.di import FlowsDi
from core.calendar.service import CalendarService
from core.clients.service_client import ServiceClient
from core.config.models import CalendarSyncConfig, ServerConfig
from core.http.client import HttpRequestKwargs
from core.models.calendar_models import (
    CalendarEvent,
    CalendarEventSource,
    CalendarEventUpsertPayload,
)
from core.models.identity_models import Company
from core.types import JsonValue
from tests.fixtures.auth import set_test_company_member_roles


class _SyncLinkClient(ServiceClient):
    def __init__(self, response: JsonValue) -> None:
        self.response: JsonValue = response
        self.posts: list[tuple[str, str]] = []
        self.patches: list[tuple[str, str]] = []

    @override
    async def post(
        self,
        service: str,
        path: str,
        timeout: float = 30.0,
        **kwargs: Unpack[HttpRequestKwargs],
    ) -> JsonValue:
        _ = timeout
        _ = kwargs
        self.posts.append((service, path))
        return self.response

    @override
    async def patch(
        self,
        service: str,
        path: str,
        timeout: float = 30.0,
        **kwargs: Unpack[HttpRequestKwargs],
    ) -> JsonValue:
        _ = timeout
        _ = kwargs
        self.patches.append((service, path))
        return self.response


def _service(di: FlowsDi, client: ServiceClient, server: ServerConfig) -> CalendarService:
    return CalendarService(
        di.oauth_service,
        client,
        CalendarSyncConfig(),
        server,
    )


def _meeting(unique_id: str, *, kind: str = "meeting") -> CalendarEventUpsertPayload:
    start = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)
    return CalendarEventUpsertPayload(
        timezone="UTC",
        title=f"Meet {unique_id}",
        kind=kind,
        source=CalendarEventSource.PLATFORM,
        start_at=start,
        end_at=start + timedelta(hours=1),
        mailbox_binding_id=f"box_{unique_id}",
    )


_MISSING_BASE = "Sync meeting requires server.platform_public_base_url in configuration."


@pytest.mark.asyncio
@pytest.mark.parametrize("public_base", [None, "", "   "])
async def test_sync_meeting_rejects_blank_public_base_before_sync(
    di: FlowsDi,
    unique_id: str,
    public_base: str | None,
) -> None:
    client = _SyncLinkClient({"link_token": "tok", "channel_id": "ch", "join_url": "https://join"})
    service = _service(di, client, ServerConfig(platform_public_base_url=public_base))
    with pytest.raises(ValueError, match=_MISSING_BASE):
        _ = await service.upsert_event(
            None,
            _meeting(unique_id),
            f"user_{unique_id}",
            f"co_{unique_id}",
        )
    assert client.posts == []
    assert client.patches == []


@pytest.mark.asyncio
async def test_sync_meeting_validation_runs_before_the_public_base_gate(
    di: FlowsDi,
    unique_id: str,
) -> None:
    client = _SyncLinkClient({})
    service = _service(di, client, ServerConfig(platform_public_base_url=None))
    start = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)
    with pytest.raises(ValueError, match="Calendar event start_at must be before end_at"):
        _ = await service.upsert_event(
            None,
            CalendarEventUpsertPayload(
                timezone="UTC",
                title="late",
                kind="meeting",
                start_at=start,
                end_at=start,
                mailbox_binding_id=f"box_{unique_id}",
            ),
            f"user_{unique_id}",
            f"co_{unique_id}",
        )
    with pytest.raises(ValueError, match="mailbox_binding_id must not be empty"):
        _ = await service.upsert_event(
            None,
            CalendarEventUpsertPayload(
                timezone="UTC",
                title="blank box",
                kind="meeting",
                start_at=start,
                end_at=start + timedelta(hours=1),
                mailbox_binding_id=" ",
            ),
            f"user_{unique_id}",
            f"co_{unique_id}",
        )
    with pytest.raises(
        ValueError, match="mailbox_binding_id is required for platform calendar events"
    ):
        _ = await service.upsert_event(
            None,
            CalendarEventUpsertPayload(
                timezone="UTC",
                title="no box",
                kind="meeting",
                start_at=start,
                end_at=start + timedelta(hours=1),
                mailbox_binding_id=None,
            ),
            f"user_{unique_id}",
            f"co_{unique_id}",
        )
    assert client.posts == []


@pytest.mark.asyncio
async def test_plain_event_does_not_require_public_base(
    di: FlowsDi,
    unique_id: str,
) -> None:
    client = _SyncLinkClient({})
    service = _service(di, client, ServerConfig(platform_public_base_url=None))
    event = await service.upsert_event(
        None,
        _meeting(unique_id, kind="event"),
        f"user_{unique_id}",
        f"co_{unique_id}",
    )
    assert client.posts == []
    assert event.deep_link is None
    assert "sync_link_token" not in event.metadata
    stored = await CalendarEvent.by_event_id(event_id=event.event_id, company_id=f"co_{unique_id}")
    assert stored is not None
    assert stored.kind == "event"


@pytest.mark.asyncio
async def test_sync_meeting_stores_link_from_sync_response(
    di: FlowsDi,
    unique_id: str,
) -> None:
    company_id = f"co_{unique_id}"
    user_id = f"user_{unique_id}"
    _ = await Company.set(
        Company(
            company_id=company_id,
            name=f"Cal {unique_id}",
            subdomain=f"c{unique_id}"[:32],
            owner_user_id=user_id,
            members={user_id: ["owner"]},
        )
    )
    await set_test_company_member_roles(
        di.authz_service, company_id=company_id, user_id=user_id, roles=["owner"]
    )
    created = {
        "link_token": "tok-1",
        "channel_id": "ch-1",
        "join_url": "https://meet.example/join/tok-1",
    }
    client = _SyncLinkClient(created)
    service = _service(di, client, ServerConfig(platform_public_base_url="https://linnex.io"))
    event = await service.upsert_event(None, _meeting(unique_id), user_id, company_id)
    assert client.posts == [("sync", "/sync/api/v1/calls/links")]
    assert client.patches == []
    assert event.deep_link == "https://meet.example/join/tok-1"
    assert event.metadata["sync_link_token"] == "tok-1"
    assert event.metadata["sync_channel_id"] == "ch-1"
    assert event.metadata["sync_meeting"] == "1"
    stored = await CalendarEvent.by_event_id(event_id=event.event_id, company_id=company_id)
    assert stored is not None
    assert stored.deep_link == event.deep_link
    assert stored.metadata["sync_link_token"] == "tok-1"

    updated = {
        "link_token": "tok-1",
        "channel_id": "ch-1",
        "join_url": "https://meet.example/join/tok-1b",
    }
    client.response = updated
    again = await service.upsert_event(event.event_id, _meeting(unique_id), user_id, company_id)
    assert client.posts == [("sync", "/sync/api/v1/calls/links")]
    assert client.patches == [("sync", "/sync/api/v1/calls/links/tok-1")]
    assert again.deep_link == "https://meet.example/join/tok-1b"
    assert again.event_id == event.event_id


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("response", "message"),
    [
        ([], "Sync call link create response must be a JSON object"),
        ({}, "sync calls/links response has no link_token"),
        ({"link_token": ""}, "sync calls/links response has no link_token"),
        ({"link_token": 1}, "sync calls/links response has no link_token"),
        ({"link_token": "tok"}, "sync calls/links response has no channel_id"),
        (
            {"link_token": "tok", "channel_id": ""},
            "sync calls/links response has no channel_id",
        ),
        (
            {"link_token": "tok", "channel_id": "ch"},
            "sync calls/links response has no join_url",
        ),
        (
            {"link_token": "tok", "channel_id": "ch", "join_url": ""},
            "sync calls/links response has no join_url",
        ),
    ],
)
async def test_sync_meeting_rejects_incomplete_link_response(
    di: FlowsDi,
    unique_id: str,
    response: JsonValue,
    message: str,
) -> None:
    company_id = f"co_{unique_id}"
    user_id = f"user_{unique_id}"
    _ = await Company.set(
        Company(
            company_id=company_id,
            name=f"Cal {unique_id}",
            subdomain=f"c{unique_id}"[:32],
            owner_user_id=user_id,
            members={user_id: ["owner"]},
        )
    )
    await set_test_company_member_roles(
        di.authz_service, company_id=company_id, user_id=user_id, roles=["owner"]
    )
    client = _SyncLinkClient(response)
    service = _service(di, client, ServerConfig(platform_public_base_url="https://linnex.io"))
    with pytest.raises(ValueError, match=message):
        _ = await service.upsert_event(None, _meeting(unique_id), user_id, company_id)
    assert client.posts == [("sync", "/sync/api/v1/calls/links")]
