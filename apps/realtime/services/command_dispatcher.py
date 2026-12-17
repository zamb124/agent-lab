"""Асинхронный outbox-диспетчер команд bus.

Команда (`*_requested`) после durable ingest исполняется не в пути RPC-ack,
а фоновой задачей этого диспетчера — паттерн lane relay (`publish_lane_commit`
быстрый путь + `relay_lane_commits` backstop), перенесённый на команды.

Инварианты состояния:
- `received` — POST владельцу никогда не выполнялся, re-dispatch безопасен;
- `dispatched` — POST мог начаться, состояние исполнения неопределённо,
  автоматический re-dispatch запрещён, терминирует sweeper deadline'а.

Claim — атомарный `UPDATE … WHERE processing_state='received'`: выигравший
rowcount=1 единственный переходит к POST. Retry — только ошибки установки
соединения (`httpx2.ConnectError`/`ConnectTimeout` в цепочке причин): запрос
гарантированно не достиг владельца (rolling deploy). Read timeout и 5xx после
accept — исполнение возможно идёт, повтор запрещён риском дубля мутации.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import httpx2

from apps.realtime.models.platform_event_log import PlatformEventLog
from core.clients.service_client import NAMESPACE_HEADER, ServiceClient, ServiceClientError
from core.config.models import RealtimeConfig
from core.events.contract import EventDelivery, PlatformEvent, PlatformEventMeta
from core.internal_context_headers import build_internal_context_headers
from core.logging import get_logger
from core.realtime.command_owners import owner_service_for_event_type
from core.realtime.models import BusProcessingState
from core.realtime.submit import submit_platform_event
from core.utils.background import run_with_log_context
from core.utils.time import utcnow

logger = get_logger(__name__)

_RETRY_CAP_MULTIPLIER = 16


def is_connect_error(exc: ServiceClientError) -> bool:
    """Ошибка — отказ/таймаут установки соединения: запрос не достиг владельца."""
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, (httpx2.ConnectError, httpx2.ConnectTimeout)):
            return True
        current = current.__cause__ or current.__context__
    return False


class CommandDispatcher:
    """Fast-path dispatch и backstop-сканер stranded-команд."""

    def __init__(self, realtime: RealtimeConfig) -> None:
        if realtime.dispatch_max_concurrent < 1:
            raise ValueError("realtime.dispatch_max_concurrent must be greater than 0.")
        self._stranded_after_seconds: float = realtime.dispatch_stranded_after_seconds
        self._retry_base_seconds: float = realtime.dispatch_connect_retry_base_seconds
        self._shutdown_grace_seconds: float = realtime.dispatch_shutdown_grace_seconds
        self._semaphore: asyncio.Semaphore = asyncio.Semaphore(realtime.dispatch_max_concurrent)
        self._in_flight: set[str] = set()
        self._tasks: set[asyncio.Task[None]] = set()
        self._closed: bool = False

    def dispatch_new(self, command: PlatformEvent, deadline_at: datetime) -> None:
        """Быстрый путь после insert: фоновая задача без блокировки ingest."""
        if self._closed:
            logger.warning(
                "realtime.dispatch.after_close",
                event_id=command.event_id,
                event_type=command.type,
            )
            return
        if command.event_id in self._in_flight:
            return
        self._in_flight.add(command.event_id)
        task = run_with_log_context(
            self._execute(command, deadline_at),
            name=f"realtime.dispatch.{command.event_id}",
            background_kind="dispatch",
        )
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def dispatch_stranded(self) -> int:
        """Подхват команд в `received`, чей fast path умер вместе с прошлым процессом."""
        threshold = utcnow() - timedelta(seconds=self._stranded_after_seconds)
        rows = await PlatformEventLog.list_stranded_received_by_created_at_asc(created_before=threshold, limit=100)
        picked = 0
        for row in rows:
            if row.event_id in self._in_flight:
                continue
            if row.deadline_at is None:
                raise ValueError(f"Missing command deadline for {row.event_id}")
            # Oxyde читает UTC из timestamp без tzinfo.
            self.dispatch_new(row.platform_event(), row.deadline_at.replace(tzinfo=UTC))
            picked += 1
        if picked:
            logger.warning("realtime.dispatch.stranded", count=picked)
        return picked

    async def aclose(self) -> None:
        """Прекратить приём и дождаться/отменить in-flight задачи."""
        self._closed = True
        if not self._tasks:
            return
        done, pending = await asyncio.wait(self._tasks, timeout=self._shutdown_grace_seconds)
        for task in pending:
            _ = task.cancel()
        if pending:
            _ = await asyncio.wait(pending, timeout=1.0)
        _ = done

    async def _execute(self, command: PlatformEvent, deadline_at: datetime) -> None:
        try:
            async with self._semaphore:
                await self._execute_claimed(command, deadline_at)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception(
                "realtime.dispatch.failed",
                event_id=command.event_id,
                event_type=command.type,
            )
        finally:
            self._in_flight.discard(command.event_id)

    async def _execute_claimed(self, command: PlatformEvent, deadline_at: datetime) -> None:
        owner = owner_service_for_event_type(command.type)
        claimed = await PlatformEventLog.claim_received_for_dispatch(command.event_id)
        if not claimed:
            logger.info(
                "realtime.dispatch.claim_lost",
                event_id=command.event_id,
                event_type=command.type,
            )
            return
        await self._post_owner(command, owner, deadline_at)

    async def _post_owner(self, command: PlatformEvent, owner: str, deadline_at: datetime) -> None:
        actor = command.meta.actor_user_id
        if not actor:
            raise ValueError(f"Missing command actor for {command.event_id}")
        client = ServiceClient()
        path = f"/{owner}/api/internal/realtime/command"
        attempt: int = 0
        while (remaining := (deadline_at - utcnow()).total_seconds()) > 0:
            attempt += 1
            try:
                headers = build_internal_context_headers(company_id=command.company_id, user_id=actor)
                headers[NAMESPACE_HEADER] = command.meta.namespace
                _ = await client.post(
                    owner,
                    path,
                    headers=headers,
                    json=command.model_dump(mode="json"),
                    timeout=remaining,
                )
                return
            except ServiceClientError as exc:
                if exc.status_code is not None and 400 <= exc.status_code < 500:
                    failed = _owner_failed_event(command, exc)
                    _ = await submit_platform_event(failed)
                    await PlatformEventLog.set_processing_state(
                        command.event_id, BusProcessingState.FAILED
                    )
                    return
                if not is_connect_error(exc):
                    logger.warning(
                        "realtime.dispatch.ambiguous_failure",
                        event_id=command.event_id,
                        owner=owner,
                        status_code=exc.status_code,
                        detail=str(exc)[:500],
                    )
                    return
                remaining = (deadline_at - utcnow()).total_seconds()
                if remaining <= 0:
                    logger.warning(
                        "realtime.dispatch.retry_budget_exhausted",
                        event_id=command.event_id,
                        owner=owner,
                        attempts=attempt,
                    )
                    return
                base: float = self._retry_base_seconds
                delay: float = min(
                    base * float(1 << (attempt - 1)),
                    base * float(_RETRY_CAP_MULTIPLIER),
                    remaining,
                )
                logger.info(
                    "realtime.dispatch.retry",
                    event_id=command.event_id,
                    owner=owner,
                    attempt=attempt,
                    delay_seconds=round(delay, 3),
                )
                await asyncio.sleep(delay)



def _owner_failed_event(command: PlatformEvent, error: ServiceClientError) -> PlatformEvent:
    failed_type = command.type[: -len("_requested")] + "_failed"
    actor_user_id = command.meta.actor_user_id
    if actor_user_id is None or not actor_user_id:
        raise ValueError(f"command {command.event_id} missing meta.actor_user_id")
    detail = error.response_text if error.response_text else str(error)
    return PlatformEvent(
        type=failed_type,
        company_id=command.company_id,
        payload={
            "error_code": "owner_rejected",
            "error_detail": detail,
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
