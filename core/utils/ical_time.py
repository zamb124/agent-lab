"""Единая граница iCalendar для почты и CalDAV."""

import re
from datetime import datetime

from core.utils.time import parse_instant, resolve_local, time_zone

_DATE_TIME = re.compile(r"[0-9]{8}T[0-9]{6}Z?")


def ical_zone(key: str) -> str | None:
    zones = [part[5:].strip('"') for part in key.split(";")[1:] if part.upper().startswith("TZID=")]
    if not zones:
        return None
    (zone,) = zones
    return time_zone(zone).key


def ical_instant(key: str, value: str) -> datetime:
    zone = ical_zone(key)
    if not _DATE_TIME.fullmatch(value):
        raise ValueError("Expected iCalendar DATE-TIME")
    if value.endswith("Z"):
        if zone is not None:
            raise ValueError("UTC and TZID cannot be combined")
        return datetime.strptime(value, "%Y%m%dT%H%M%S%z")
    if zone is None:
        raise ValueError("Floating iCalendar time has no timezone")
    return resolve_local(datetime.strptime(value, "%Y%m%dT%H%M%S"), zone)


def format_ical_instant(value: datetime) -> str:
    return parse_instant(value).strftime("%Y%m%dT%H%M%SZ")
