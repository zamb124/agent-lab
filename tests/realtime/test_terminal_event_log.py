"""Исход команды в логе шины: запрошенный кадр не терминальный, последний исход новее."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from apps.realtime.models.platform_event_log import PlatformEventLog
from core.realtime.models import BusProcessingState


def _row(
    *,
    event_id: str,
    event_type: str,
    causation_id: str,
    created_at: datetime,
) -> PlatformEventLog:
    return PlatformEventLog(
        event_id=event_id,
        type=event_type,
        company_id="system",
        meta={"ts": 1, "source": "system"},
        processing_state=BusProcessingState.PUBLISHED.value,
        created_at=created_at,
        updated_at=created_at,
        payload={},
        causation_id=causation_id,
    )


async def test_latest_terminal_ignores_request_and_other_causation(unique_id: str) -> None:
    """Новее failed, а не более ранний succeeded. requested и чужой causation не считаются."""
    causation_id = f"cause-{unique_id}"
    other = f"other-{unique_id}"
    now = datetime.now(UTC)
    rows = [
        _row(
            event_id=f"req-{unique_id}",
            event_type="networkle/entity/update_requested",
            causation_id=causation_id,
            created_at=now,
        ),
        _row(
            event_id=f"ok-{unique_id}",
            event_type="networkle/entity/update_succeeded",
            causation_id=causation_id,
            created_at=now - timedelta(minutes=2),
        ),
        _row(
            event_id=f"bad-{unique_id}",
            event_type="networkle/entity/update_failed",
            causation_id=causation_id,
            created_at=now - timedelta(minutes=1),
        ),
        _row(
            event_id=f"foreign-{unique_id}",
            event_type="networkle/entity/update_succeeded",
            causation_id=other,
            created_at=now,
        ),
    ]
    try:
        for row in rows:
            _ = await PlatformEventLog.create(row)
        assert await PlatformEventLog.has_terminal(causation_id)
        assert not await PlatformEventLog.has_terminal(f"missing-{unique_id}")
        latest = await PlatformEventLog.latest_terminal_by_created_at_desc(causation_id)
        assert latest is not None
        assert latest.event_id == f"bad-{unique_id}"
        assert latest.type == "networkle/entity/update_failed"
    finally:
        for row in rows:
            _ = await PlatformEventLog.objects.filter(event_id=row.event_id).delete()
