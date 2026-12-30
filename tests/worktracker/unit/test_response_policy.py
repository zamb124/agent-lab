"""Рабочие минуты на границах смен и переходах местного времени."""

import pytest
from pydantic import ValidationError

from core.utils.time import parse_instant
from core.worktracker.models.response import QueueResponse, ResponsePolicy


def schedule(**changes) -> ResponsePolicy:
    return ResponsePolicy.model_validate(dict(
        enabled=True, timezone="UTC", starts="09:00", ends="17:00",
        weekdays=[0, 1, 2, 3, 4], first_minutes=60, next_minutes=15,
    ) | changes)


@pytest.mark.parametrize(("changes", "since", "opening", "due"), [
    ({}, "2026-03-06T16:30:00Z", "2026-03-06T16:30:00Z", "2026-03-09T09:30:00Z"),
    ({"days_off": ["2026-03-09"]}, "2026-03-06T17:00:00Z", "2026-03-10T09:00:00Z", "2026-03-10T10:00:00Z"),
    ({"starts": "22:00", "ends": "03:00"}, "2026-03-07T01:30:00Z", "2026-03-07T01:30:00Z", "2026-03-07T02:30:00Z"),
    ({"timezone": "Asia/Kathmandu"}, "2026-03-09T03:00:00Z", "2026-03-09T03:15:00Z", "2026-03-09T04:15:00Z"),
    ({"timezone": "America/New_York", "weekdays": [6], "starts": "02:30", "ends": "04:00"},
     "2026-03-08T06:00:00Z", "2026-03-08T07:00:00Z", "2026-03-08T08:00:00Z"),
    ({"timezone": "America/New_York", "weekdays": [6], "starts": "01:30", "ends": "02:00"},
     "2026-11-01T04:00:00Z", "2026-11-01T05:30:00Z", "2026-11-01T06:30:00Z"),
    ({"starts": "00:00", "ends": "00:00"}, "2026-03-09T23:30:00Z", "2026-03-09T23:30:00Z", "2026-03-10T00:30:00Z"),
])
def test_shift(changes, since: str, opening: str, due: str) -> None:
    assert schedule(**changes).window(parse_instant(since), first=True) == (parse_instant(opening), parse_instant(due))


@pytest.mark.parametrize("changes", [
    {"weekdays": []}, {"weekdays": [1, 1]}, {"first_minutes": 0}, {"operator_ids": [""]},
    {"timezone": "Not/Exists"}, {"starts": "24:00"}, {"days_off": ["2026-02-29"]},
])
def test_invalid_shift(changes) -> None:
    with pytest.raises(ValidationError):
        schedule(**changes)


def test_next_response_clock_and_pause() -> None:
    start = parse_instant("2026-03-06T16:00:00Z")
    phase = QueueResponse(activity_at=start, waiting_since=start, first_answered_at=start)
    assert phase.alarms(None) == phase.alarms(schedule(enabled=False)) == (None, start)
    deadline = parse_instant("2026-03-06T16:15:00Z")
    assert phase.alarms(schedule()) == (deadline, start)
    phase.notified = True
    assert phase.alarms(schedule()) == (deadline, deadline)
    phase.escalated = True
    assert phase.alarms(schedule()) == (deadline, None)
    phase.waiting_since = None
    assert phase.alarms(schedule()) == (None, None)
