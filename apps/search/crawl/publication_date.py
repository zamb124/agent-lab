"""Дата публикации в календаре источника, без пересчёта на сутки UTC."""

from datetime import date

from core.types import JsonValue
from core.utils.time import parse_calendar_day, parse_instant


def publication_date(value: JsonValue) -> date | None:
    if not isinstance(value, str):
        return None
    token = value.strip()
    try:
        if len(token) > 10:
            _ = parse_instant(token)
        return parse_calendar_day(token[:10])
    except ValueError:
        return None
