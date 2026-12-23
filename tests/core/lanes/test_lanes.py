"""Тесты строгих полос ``core/lanes`` на реальном Postgres (`platform_stock`).

Проверяют: сериализацию коммитов в одной полосе, параллельность разных полос,
replay по ``idempotency_key``, ``lane_busy`` по ``lock_timeout``, захват
нескольких полос без deadlock и relay неопубликованных коммитов.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable, Callable

import pytest
from oxyde import atomic, execute_raw
from pydantic import BaseModel

from core.config import get_settings
from core.errors.boundary import PlatformConflictError, PlatformUnavailableError
from core.events.contract import PlatformEvent, PlatformEventMeta
from core.events.registry import register_platform_event
from core.lanes import (
    LaneCommit,
    LaneOutcome,
    LaneRun,
    LaneScope,
    lane_id_for,
    publish_lane_run,
    relay_lane_commits,
    run_in_lanes,
)
from core.utils.time import utcnow

_DB = "stock"
_TEST_EVENT_TYPE = "lanes/test/ping"


class _PingPayload(BaseModel):
    seq: int


class _PingResult(BaseModel):
    tick: int
    seq: int


register_platform_event(_TEST_EVENT_TYPE, _PingPayload, description="Lane test ping")


def _ping_event(company_id: str, seq: int) -> PlatformEvent:
    return PlatformEvent(
        type=_TEST_EVENT_TYPE,
        company_id=company_id,
        payload=_PingPayload(seq=seq).model_dump(),
        meta=PlatformEventMeta(source="system", actor_user_id="tester"),
    )


async def _run(
    lane_id: str,
    *,
    company_id: str,
    tick: int,
    key: str | None = None,
    command_type: str = "lanes/test/command",
    inside: Callable[[], Awaitable[object]] | None = None,
    additional: tuple[str, ...] = (),
    with_event: bool = False,
) -> tuple[_PingResult, LaneCommit, bool]:
    async def body(scope: LaneScope) -> LaneOutcome[_PingResult]:
        if inside is not None:
            _ = await inside()
        seq = scope.seq(lane_id)
        events = [_ping_event(company_id, seq)] if with_event else []
        return LaneOutcome(result=_PingResult(tick=tick, seq=seq), events=events)

    run = await run_in_lanes(
        [lane_id, *additional],
        company_id=company_id,
        using=_DB,
        idempotency_key=key or uuid.uuid7().hex,
        command_type=command_type,
        actor_user_id="tester",
        result_type=_PingResult,
        body=body,
    )
    return run.result, run.commit, run.replayed


@pytest.mark.asyncio
async def test_same_lane_serializes_in_order(unique_id: str) -> None:
    """Параллельные команды одной полосы коммитятся по одной, seq строго растёт."""
    company_id = f"co-{unique_id}"
    lane = lane_id_for("test", company_id, "serialize")
    active = False
    start = asyncio.Barrier(6)

    async def check_exclusive() -> None:
        nonlocal active
        assert not active, "lane bodies must not overlap"
        active = True
        try:
            _ = await execute_raw("SELECT 1", using=_DB)
        finally:
            active = False

    async def one(tick: int) -> int:
        _ = await start.wait()
        result, _, _ = await _run(lane, company_id=company_id, tick=tick, inside=check_exclusive)
        return result.seq

    seqs = await asyncio.gather(*(one(i) for i in range(start.parties)))
    assert sorted(seqs) == list(range(1, 7)), "lane seq must be gap-free 1..6"


@pytest.mark.asyncio
async def test_different_lanes_run_in_parallel(unique_id: str) -> None:
    """Все четыре транзакции одновременно внутри body после захвата своих полос."""
    company_id = f"co-{unique_id}"
    lanes = [lane_id_for("test", company_id, f"par-{i}") for i in range(4)]
    inside = asyncio.Barrier(len(lanes))
    async with asyncio.timeout(10), asyncio.TaskGroup() as group:
        runs = [
            group.create_task(_run(lane, company_id=company_id, tick=i, inside=inside.wait))
            for i, lane in enumerate(lanes)
        ]
    assert [run.result()[0].seq for run in runs] == [1, 1, 1, 1]


@pytest.mark.asyncio
async def test_replay_returns_receipt_without_reexecuting(unique_id: str) -> None:
    """Повтор с тем же idempotency_key возвращает квитанцию, body не исполняется."""
    company_id = f"co-{unique_id}"
    lane = lane_id_for("test", company_id, "replay")
    key = uuid.uuid7().hex
    first_result, first_commit, first_replayed = await _run(
        lane, company_id=company_id, tick=7, key=key
    )
    assert not first_replayed

    executed = False

    async def forbidden_body(scope: LaneScope) -> LaneOutcome[_PingResult]:
        nonlocal executed
        executed = True
        return LaneOutcome(result=_PingResult(tick=-1, seq=-1), events=[])

    replay = await run_in_lanes(
        [lane],
        company_id=company_id,
        using=_DB,
        idempotency_key=key,
        command_type="lanes/test/command",
        actor_user_id="tester",
        result_type=_PingResult,
        body=forbidden_body,
    )
    assert replay.replayed
    assert not executed
    assert replay.result == first_result
    assert replay.commit.lane_commit_id == first_commit.lane_commit_id

    with pytest.raises(PlatformConflictError):
        await _run(lane, company_id=company_id, tick=1, key=key, command_type="lanes/test/other")


@pytest.mark.asyncio
async def test_multi_lane_lock_order_no_deadlock(unique_id: str) -> None:
    """[A,B] и [B,A] захватывают полосы в одном порядке — deadlock не возникает."""
    company_id = f"co-{unique_id}"
    lane_a = lane_id_for("test", company_id, "m-a")
    lane_b = lane_id_for("test", company_id, "m-b")

    start = asyncio.Barrier(2)

    async def commit(first: str, second: str, tick: int) -> int:
        _ = await start.wait()
        result, _, _ = await _run(first, company_id=company_id, tick=tick, additional=(second,))
        return result.seq

    async with asyncio.timeout(10), asyncio.TaskGroup() as group:
        ab = group.create_task(commit(lane_a, lane_b, 1))
        ba = group.create_task(commit(lane_b, lane_a, 2))
    assert sorted([ab.result(), ba.result()]) == [1, 2]


@pytest.mark.asyncio
async def test_lock_timeout_maps_to_lane_busy(
    unique_id: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Строка полосы, удерживаемая другой транзакцией дольше lock_timeout — lane_busy."""
    company_id = f"co-{unique_id}"
    lane = lane_id_for("test", company_id, "busy")
    await _run(lane, company_id=company_id, tick=0)  # строка курсора существует

    locked = asyncio.Event()
    release = asyncio.Event()

    async def holder() -> None:
        async with atomic(using=_DB):
            _ = await execute_raw(
                "UPDATE lane_cursors SET updated_at = updated_at WHERE lane_id = $1",
                [lane],
                using=_DB,
            )
            locked.set()
            await release.wait()

    holder_task = asyncio.create_task(holder())
    await locked.wait()
    lanes_config = get_settings().lanes
    monkeypatch.setattr(lanes_config, "lock_timeout_ms", 150)
    try:
        with pytest.raises(PlatformUnavailableError):
            await _run(lane, company_id=company_id, tick=1)
    finally:
        release.set()
        await holder_task

    # Полоса снова доступна, seq без пропусков.
    result, _commit, _ = await _run(lane, company_id=company_id, tick=2)
    assert result.seq == 2


@pytest.mark.asyncio
async def test_relay_publishes_pending_commit(service_processes, unique_id: str) -> None:
    """Коммит без быстрого пути публикуется relay ровно один раз."""
    _ = service_processes
    company_id = f"co-{unique_id}"
    lane = lane_id_for("test", company_id, "relay")
    result, commit, _ = await _run(lane, company_id=company_id, tick=3, with_event=True)
    assert result.seq == 1
    assert commit.published_at is None

    # Relay по нашей полосе: глобальный sweep под xdist заполняет limit
    # чужими коммитами и публикует события чужого каталога — scoped вызов
    # детерминированно доезжает именно наш коммит.
    relayed = await relay_lane_commits(
        using=_DB, created_before=utcnow(), limit=100, lane_id=lane
    )
    # 0 возможен: чужой глобальный sweep (maintenance-тик соседнего воркера)
    # мог опубликовать наш коммит до нас — проверка ниже на факт.
    assert relayed in (0, 1)
    stored = await LaneCommit.by_lane_commit_id(commit.lane_commit_id, using=_DB)
    assert stored is not None
    assert stored.published_at is not None

    # Повторный scoped relay не дублирует коммит.
    again = await relay_lane_commits(
        using=_DB, created_before=utcnow(), limit=100, lane_id=lane
    )
    assert again == 0
    pending = await LaneCommit.list_unpublished_by_lane_id_and_lane_seq_asc(
        created_before=utcnow(), limit=1000, using=_DB, lane_id=lane
    )
    assert pending == []
    still = await LaneCommit.by_lane_commit_id(commit.lane_commit_id, using=_DB)
    assert still is not None and still.published_at is not None

    # Повтор команды с тем же ключом — replay; publish_lane_run допубликует безопасно.
    replay_result, replay_commit, replayed = await _run(
        lane, company_id=company_id, tick=99, key=commit.idempotency_key
    )
    assert replayed
    await publish_lane_run(
        LaneRun(result=replay_result, commit=replay_commit, replayed=True), using=_DB
    )
