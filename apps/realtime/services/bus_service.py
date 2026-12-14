"""Bus: persist PlatformEvent, XADD, Centrifugo publish, dispatch `_requested`."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from oxyde.exceptions import IntegrityError

from apps.realtime.models.platform_event_log import PlatformEventLog
from apps.realtime.services.command_dispatcher import CommandDispatcher
from core.config.models import RealtimeConfig
from core.events.contract import (
    PLATFORM_EVENTS_STREAM,
    EventDelivery,
    PlatformEvent,
    PlatformEventMeta,
    assert_platform_event_type,
)
from core.events.redis_client import require_platform_events_redis
from core.logging import get_logger
from core.logging.attributes import EVENT_PLATFORM_EVENT_PUBLISHED
from core.push.delivery import deliver_offline_push
from core.realtime.centrifugo_client import centrifugo_presence_stats, centrifugo_publish
from core.realtime.channels import centrifugo_channels_for_delivery, user_channel
from core.realtime.command_owners import is_command_event_type, owner_service_for_event_type
from core.realtime.models import BusProcessingState
from core.types import JsonObject, require_json_object
from core.utils.time import utcnow

logger = get_logger(__name__)

_TERMINAL_FAILED_DETAIL = "deadline_exceeded"


class RealtimeBusService:
    def __init__(self, realtime: RealtimeConfig, command_dispatcher: CommandDispatcher) -> None:
        if realtime.command_deadline_seconds <= 0:
            raise ValueError("realtime.command_deadline_seconds must be greater than 0.")
        self.command_deadline_seconds: int = realtime.command_deadline_seconds
        self.command_dispatcher: CommandDispatcher = command_dispatcher

    async def ingest(self, event: PlatformEvent) -> PlatformEvent:
        _ = assert_platform_event_type(event.type)
        existing = await self._event(event.event_id)
        if existing is not None:
            return existing

        owner_service: str | None = None
        deadline_at: datetime | None = None
        processing_state = BusProcessingState.PUBLISHED
        if is_command_event_type(event.type):
            owner_service = owner_service_for_event_type(event.type)
            processing_state = BusProcessingState.RECEIVED
            deadline_at = datetime.now(timezone.utc) + timedelta(
                seconds=self.command_deadline_seconds
            )

        terminal_causation = await self._command_terminal_causation(event)
        if terminal_causation is not None:
            first_terminal = await PlatformEventLog.first_terminal_by_created_at_asc(terminal_causation)
            if first_terminal is not None:
                logger.warning(
                    "realtime.terminal.duplicate",
                    event_id=event.event_id,
                    event_type=event.type,
                    causation_id=terminal_causation,
                    first_terminal_id=first_terminal.event_id,
                    first_terminal_type=first_terminal.type,
                )
                return first_terminal.platform_event()

        inserted = await self.insert_if_absent(
            event,
            processing_state=processing_state,
            owner_service=owner_service,
            deadline_at=deadline_at,
            terminal_of_event_id=terminal_causation,
        )
        if not inserted:
            stored = await self._event(event.event_id)
            if stored is None:
                if terminal_causation is not None:
                    # Гонка терминалов: уникальный индекс terminal_of_event_id отклонил
                    # insert — первый терминал записан конкурентом, дубль не публикуем.
                    first_terminal = await PlatformEventLog.first_terminal_by_created_at_asc(terminal_causation)
                    if first_terminal is not None:
                        logger.warning(
                            "realtime.terminal.duplicate",
                            event_id=event.event_id,
                            event_type=event.type,
                            causation_id=terminal_causation,
                            first_terminal_id=first_terminal.event_id,
                            first_terminal_type=first_terminal.type,
                        )
                        return first_terminal.platform_event()
                raise RuntimeError(f"platform_event_log race: missing {event.event_id}")
            return stored

        await _xadd_platform_event(event)
        await self._publish_to_centrifugo(event)
        await self._maybe_offline_push(event)
        logger.info(
            EVENT_PLATFORM_EVENT_PUBLISHED,
            platform_event_type=event.type,
            company_id=event.company_id,
        )

        if is_command_event_type(event.type):
            # Ack не ждёт исполнения: outbox-диспетчер исполняет фоном,
            # исход приходит терминалом. Порядок исполнения команд не
            # гарантирован — сериализация леджерных эффектов в lanes.
            self.command_dispatcher.dispatch_new(event)
        elif terminal_causation is not None:
            await PlatformEventLog.mark_command_terminal_reached(terminal_causation)
        return event

    async def _command_terminal_causation(self, event: PlatformEvent) -> str | None:
        """causation_id, если событие — верифицированный терминал команды.

        Верификация — base-match со строкой команды: тип события
        `<base>_succeeded`/`_failed`, строка causation существует и её тип —
        `<base>_requested`. Доменные push с суффиксом (`sync/call/recording_failed`)
        верификацию не проходят и в первый-терминал/state machine не попадают.
        """
        if not _is_terminal_type(event.type):
            return None
        causation_id = event.meta.causation_id
        if not causation_id:
            return None
        command_row = await PlatformEventLog.get(causation_id)
        if command_row is None:
            return None
        base = event.type.rsplit("_", 1)[0]
        if command_row.type != f"{base}_requested":
            return None
        return causation_id

    async def get_event(self, event_id: str) -> PlatformEvent:
        stored = await self._event(event_id)
        if stored is None:
            raise KeyError(event_id)
        return stored

    async def get_terminal_for_causation(self, causation_id: str) -> PlatformEvent:
        row = await PlatformEventLog.first_terminal_by_created_at_asc(causation_id)
        if row is None:
            raise KeyError(causation_id)
        return row.platform_event()

    async def sweep_expired_commands(self) -> int:
        now = datetime.now(timezone.utc)
        expired = await self._expired_commands(now=now, limit=100)
        swept = 0
        for command in expired:
            if await PlatformEventLog.first_terminal_by_created_at_asc(command.event_id) is not None:
                await self._set_processing_state(
                    command.event_id, BusProcessingState.PUBLISHED
                )
                continue
            failed = _deadline_failed_event(command)
            _ = await self.ingest(failed)
            await self._set_processing_state(
                command.event_id, BusProcessingState.DEADLINE_EXCEEDED
            )
            swept += 1
        return swept

    async def insert_if_absent(
        self,
        event: PlatformEvent,
        *,
        processing_state: BusProcessingState,
        owner_service: str | None,
        deadline_at: datetime | None,
        terminal_of_event_id: str | None = None,
    ) -> bool:
        delivery: JsonObject | None = None
        if event.delivery is not None:
            delivery = require_json_object(
                event.delivery.model_dump(mode="json"),
                "PlatformEvent.delivery",
            )
        now = utcnow()
        row = PlatformEventLog(
            event_id=event.event_id,
            type=event.type,
            company_id=event.company_id,
            payload=event.payload,
            meta=require_json_object(event.meta.model_dump(mode="json"), "PlatformEvent.meta"),
            delivery=delivery,
            processing_state=processing_state.value,
            owner_service=owner_service,
            causation_id=event.meta.causation_id,
            terminal_of_event_id=terminal_of_event_id,
            deadline_at=deadline_at,
            created_at=now,
            updated_at=now,
        )
        try:
            _ = await PlatformEventLog.create(row)
        except IntegrityError:
            return False
        return True

    async def _event(self, event_id: str) -> PlatformEvent | None:
        row = await PlatformEventLog.get(event_id)
        if row is None:
            return None
        return row.platform_event()

    async def _set_processing_state(self, event_id: str, processing_state: BusProcessingState) -> None:
        await PlatformEventLog.set_processing_state(event_id, processing_state)

    async def _expired_commands(self, *, now: datetime, limit: int) -> list[PlatformEvent]:
        if limit < 1:
            raise ValueError("limit must be >= 1")
        rows = await PlatformEventLog.list_expired_by_deadline_at_asc(now=now, limit=limit)
        return [row.platform_event() for row in rows]

    async def _has_terminal(self, causation_id: str) -> bool:
        return await PlatformEventLog.has_terminal(causation_id)

    async def _terminal(self, causation_id: str) -> PlatformEvent | None:
        row = await PlatformEventLog.latest_terminal_by_created_at_desc(causation_id)
        if row is None:
            return None
        return row.platform_event()

    async def _publish_to_centrifugo(self, event: PlatformEvent) -> None:
        if event.delivery is None or is_command_event_type(event.type):
            return
        frame = require_json_object(
            event.model_dump(mode="json", exclude={"delivery"}),
            "PlatformEvent.ws_frame",
        )
        for channel in centrifugo_channels_for_delivery(event.delivery):
            await centrifugo_publish(channel, frame)

    async def _maybe_offline_push(self, event: PlatformEvent) -> None:
        if event.delivery is None or event.delivery.user_ids is None:
            return
        if not event.type.startswith("notify/"):
            return
        payload = event.payload
        if not isinstance(payload, dict):
            raise ValueError(f"notify payload must be object, got {type(payload).__name__}")
        title = payload.get("title")
        message = payload.get("message")
        if not isinstance(title, str) or not title:
            raise ValueError("notify payload.title is required")
        if not isinstance(message, str) or not message:
            raise ValueError("notify payload.message is required")
        action_url = payload.get("action_url")
        if action_url is not None and not isinstance(action_url, str):
            raise ValueError("notify payload.action_url must be string or null")
        kind = payload.get("kind")
        if not isinstance(kind, str) or not kind:
            raise ValueError("notify payload.kind is required")
        data_raw = payload.get("data")
        data: JsonObject = {}
        if data_raw is not None:
            data = require_json_object(data_raw, "notify payload.data")
        priority = payload.get("priority")
        if not isinstance(priority, str) or not priority:
            raise ValueError("notify payload.priority is required")
        for user_id in event.delivery.user_ids:
            snapshot = await centrifugo_presence_stats(user_channel(user_id))
            if snapshot.connected:
                continue
            _ = await deliver_offline_push(
                user_id,
                title=title,
                message=message,
                action_url=action_url,
                tag=kind,
                priority=priority,
                data=data,
            )


async def _xadd_platform_event(event: PlatformEvent) -> None:
    bus = require_platform_events_redis()
    added_id = await bus.xadd(
        PLATFORM_EVENTS_STREAM,
        {"event": event.model_dump_json()},
        maxlen=bus.stream_maxlen,
        approximate=True,
    )
    if not isinstance(added_id, str) or not added_id:
        raise RuntimeError(f"XADD platform:events failed for {event.event_id}")
    logger.debug(
        "platform_event.xadd",
        event_type=event.type,
        event_id=event.event_id,
        company_id=event.company_id,
    )


def _is_terminal_type(event_type: str) -> bool:
    return event_type.endswith("_succeeded") or event_type.endswith("_failed")


def _deadline_failed_event(command: PlatformEvent) -> PlatformEvent:
    failed_type = command.type[: -len("_requested")] + "_failed"
    actor_user_id = command.meta.actor_user_id
    if actor_user_id is None or not actor_user_id:
        raise ValueError(f"command {command.event_id} missing meta.actor_user_id for deadline fail")
    return PlatformEvent(
        type=failed_type,
        company_id=command.company_id,
        payload={
            "error_code": _TERMINAL_FAILED_DETAIL,
            "error_detail": "Command deadline exceeded before owner produced a terminal event",
        },
        meta=PlatformEventMeta(
            source="system",
            actor_user_id=actor_user_id,
            causation_id=command.event_id,
            correlation_id=command.meta.correlation_id,
            trace_id=command.meta.trace_id,
            request_id=command.meta.request_id,
        ),
        delivery=EventDelivery(user_ids=[actor_user_id]),
    )
