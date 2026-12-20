"""Дата публикации в календаре источника, без пересчёта на сутки UTC."""

import re
from datetime import date

from core.types import JsonValue
from core.utils.time import parse_instant


def publication_date(value: JsonValue) -> date | None:
    if not isinstance(value, str):
        return None
    token = value.strip()
    try:
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", token):
            _ = parse_instant(token)
        return date.fromisoformat(token[:10])
    except ValueError:
        return None
