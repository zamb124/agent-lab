"""Outbox-диспетчер: fast ack, backstop stranded, first-terminal-wins."""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

import pytest
from httpx2 import AsyncClient

from apps.realtime.services.bus_service import RealtimeBusService, command_timeout_seconds
from core.di.platform import PlatformDi
from core.events.contract import EventDelivery, PlatformEvent, PlatformEventMeta
from core.realtime.models import BusProcessingState
from core.types import JsonObject
from tests.realtime.centrifugo_ws import connect_centrifugo, wait_platform_event
from tests.sync.api._helpers import seed_namespace_via_repo


@pytest.fixture
async def channel_payload(frontend_di: PlatformDi, unique_id: str) -> JsonObject:
    namespace = await seed_namespace_via_repo(frontend_di, "system", f"ns_{unique_id}")
    return {"type": "topic", "namespace": namespace, "name": f"Ch{unique_id}"}


def _command(event_id: str, user_id: str, *, payload: JsonObject | None = None) -> PlatformEvent:
    body: JsonObject = payload if payload is not None else {"name": f"ch-{event_id}"}
    return PlatformEvent(
        event_id=event_id,
        type="sync/channels/create_requested",
        company_id="system",
        payload=body,
        meta=PlatformEventMeta(source="ws", actor_user_id=user_id),
        delivery=EventDelivery(user_ids=[user_id]),
    )


def _terminal(
    event_id: str,
    causation_id: str,
    user_id: str,
    *,
    verb: str,
    payload: dict[str, object],
) -> dict[str, object]:
    return {
        "event_id": event_id,
        "type": f"sync/channels/create_{verb}",
        "company_id": "system",
        "payload": payload,
        "meta": {
            "source": "system",
            "actor_user_id": user_id,
            "causation_id": causation_id,
        },
        "delivery": {"user_ids": [user_id]},
    }


@pytest.mark.asyncio
async def test_event_ingest_rejects_command_actor(
    realtime_session_client: AsyncClient, unique_id: str, channel_payload: JsonObject,
) -> None:
    command = _command(f"e_actor_{unique_id}", "other", payload=channel_payload)
    response = await realtime_session_client.post(
        "/realtime/api/v1/internal/events", json=command.model_dump(mode="json"),
    )
    assert response.status_code == 400
    assert "platform.event" in response.text


@pytest.mark.asyncio
async def test_inbound_ack_does_not_wait_for_execution(
    realtime_client_http: AsyncClient,
    channel_payload: JsonObject,
    system_user_id: str,
    unique_id: str,
) -> None:
    """RPC ack — после durable ingest, а не после исполнения владельцем."""
    body = {
        "client": f"c_{unique_id}",
        "transport": "websocket",
        "protocol": "json",
        "encoding": "json",
        "user": system_user_id,
        "method": "platform.event",
        "data": {
            "event_id": f"e_ack_{unique_id}",
            "type": "sync/channels/create_requested",
            "company_id": "system",
            "payload": channel_payload,
            "meta": {"source": "ws"},
        },
        "meta": {"company_id": "system"},
    }
    started = time.perf_counter()
    response = await realtime_client_http.post(
        "/realtime/api/v1/internal/centrifugo/inbound",
        json=body,
    )
    elapsed = time.perf_counter() - started
    assert response.status_code == 200, response.text
    assert response.json()["result"]["data"]["accepted"] is True
    # Исполнение sync-команды занимает заметно больше 2s холодного пути;
    # ack обязан вернуться после insert+XADD — за доли секунды.
    assert elapsed < 2.0, f"ack waited for execution: {elapsed:.3f}s"


@pytest.mark.asyncio
@pytest.mark.timeout(40)
async def test_backstop_dispatches_stranded_received(
    channel_payload: JsonObject,
    realtime_event_log: RealtimeBusService,
    auth_token_system: str,
    system_user_id: str,
    unique_id: str,
) -> None:
    """Команда, застрявшая в received (крэш fast path), подхватывается backstop-сканером."""
    event_id = f"e_stranded_{unique_id}"
    command = _command(event_id, system_user_id, payload=channel_payload)
    async with connect_centrifugo(auth_token_system) as ws:
        inserted = await realtime_event_log.insert_if_absent(
            command,
            processing_state=BusProcessingState.RECEIVED,
            owner_service="sync",
            deadline_at=datetime.now(timezone.utc) + timedelta(seconds=55),
        )
        assert inserted
        terminal = await wait_platform_event(
            ws,
            type_="sync/channels/create_succeeded",
            meta_where={"causation_id": event_id},
            timeout=25.0,
        )
        assert terminal.get("type") == "sync/channels/create_succeeded"


@pytest.mark.asyncio
async def test_first_terminal_wins_and_duplicate_is_dropped(
    realtime_event_log: RealtimeBusService,
    realtime_session_client: AsyncClient,
    auth_token_system: str,
    system_user_id: str,
    unique_id: str,
) -> None:
    """Первый терминал — единственный: поздний succeeded после deadline_failed не публикуется."""
    event_id = f"e_ftw_{unique_id}"
    command = _command(event_id, system_user_id)
    inserted = await realtime_event_log.insert_if_absent(
        command,
        processing_state=BusProcessingState.DISPATCHED,
        owner_service="sync",
        deadline_at=datetime.now(timezone.utc) + timedelta(seconds=55),
    )
    if not inserted:
        raise AssertionError(f"ftw command {event_id} already existed")

    async with connect_centrifugo(auth_token_system):
        first = await realtime_session_client.post(
            "/realtime/api/v1/internal/events",
            json=_terminal(
                f"e_ftw_f_{unique_id}",
                event_id,
                system_user_id,
                verb="failed",
                payload={"error_code": "deadline_exceeded", "error_detail": "synthetic"},
            ),
        )
        assert first.status_code == 200, first.text

        # Дубль: поздний succeeded того же causation — принят идемпотентно,
        # но не публикуется в каналы и не перекрывает первый терминал.
        second = await realtime_session_client.post(
            "/realtime/api/v1/internal/events",
            json=_terminal(
                f"e_ftw_s_{unique_id}",
                event_id,
                system_user_id,
                verb="succeeded",
                payload={"id": "late"},
            ),
        )
        assert second.status_code == 200, second.text
        assert second.json()["event_id"] == f"e_ftw_f_{unique_id}"

        terminal = await realtime_session_client.get(
            f"/realtime/api/v1/events/{event_id}/terminal"
        )
        assert terminal.status_code == 200, terminal.text
        assert terminal.json()["type"] == "sync/channels/create_failed"
        assert terminal.json()["payload"]["error_code"] == "deadline_exceeded"


@pytest.mark.asyncio
async def test_reverse_race_deadline_fail_dropped_after_real_terminal(
    realtime_event_log: RealtimeBusService,
    realtime_session_client: AsyncClient,
    system_user_id: str,
    unique_id: str,
) -> None:
    """Обратная гонка: реальный succeeded первым — синтетический deadline failed дропается."""
    event_id = f"e_race_{unique_id}"
    command = _command(event_id, system_user_id)
    inserted = await realtime_event_log.insert_if_absent(
        command,
        processing_state=BusProcessingState.DISPATCHED,
        owner_service="sync",
        deadline_at=datetime.now(timezone.utc) + timedelta(seconds=55),
    )
    if not inserted:
        raise AssertionError(f"race command {event_id} already existed")

    succeeded = await realtime_session_client.post(
        "/realtime/api/v1/internal/events",
        json=_terminal(
            f"e_race_s_{unique_id}",
            event_id,
            system_user_id,
            verb="succeeded",
            payload={"id": "real"},
        ),
    )
    assert succeeded.status_code == 200, succeeded.text

    failed = await realtime_session_client.post(
        "/realtime/api/v1/internal/events",
        json=_terminal(
            f"e_race_f_{unique_id}",
            event_id,
            system_user_id,
            verb="failed",
            payload={"error_code": "deadline_exceeded", "error_detail": "synthetic"},
        ),
    )
    assert failed.status_code == 200, failed.text
    assert failed.json()["event_id"] == f"e_race_s_{unique_id}"

    terminal = await realtime_session_client.get(
        f"/realtime/api/v1/events/{event_id}/terminal"
    )
    assert terminal.json()["type"] == "sync/channels/create_succeeded"


def test_execution_budget_is_reserved_for_editor_runs() -> None:
    assert command_timeout_seconds("flows/code/execute_requested", 60) == 180
    assert command_timeout_seconds("flows/code/debug_requested", 42) == 42
    assert command_timeout_seconds("sync/channels/create_requested", 42) == 42
