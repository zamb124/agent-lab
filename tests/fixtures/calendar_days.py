"""Эталонные границы календаря для UI, модели запроса и HTTP."""

from dataclasses import dataclass
from datetime import date
from pathlib import Path

from pydantic import TypeAdapter


@dataclass(frozen=True)
class CalendarDay:
    zone: str
    day: date
    start: str | None
    end: str | None
    offsets: tuple[int, int] | None


CALENDAR_DAYS = TypeAdapter(tuple[CalendarDay, ...]).validate_json(
    Path(__file__).with_suffix(".json").read_bytes()
)
