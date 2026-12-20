"""Момент времени платформы. В домене UTC, в JSON RFC 3339 с Z."""

import re
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AfterValidator, BeforeValidator, StrictStr

from core.types import JsonValue

_RFC3339 = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
    + r"(?:\.[0-9]{1,6})?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)


def utcnow() -> datetime:
    return datetime.now(UTC)


def parse_instant(value: datetime | JsonValue) -> datetime:
    """Проверить исходный тип до автоматического разбора epoch в Pydantic."""
    if isinstance(value, str):
        if not _RFC3339.fullmatch(value) or value.endswith("-00:00"):
            raise ValueError("Expected RFC 3339 timestamp with a known offset")
        value = datetime.fromisoformat(value)
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError("Expected a timezone-aware datetime")
    try:
        return value if value.tzinfo is UTC else value.astimezone(UTC)
    except OverflowError as exc:
        raise ValueError("Timestamp outside UTC range") from exc


def format_instant(
    value: datetime | str, *, timespec: Literal["auto", "microseconds"] = "auto"
) -> str:
    return parse_instant(value).isoformat(timespec=timespec).removesuffix("+00:00") + "Z"


_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def epoch_seconds(value: datetime) -> int:
    return (parse_instant(value) - _EPOCH) // timedelta(seconds=1)


def epoch_milliseconds(value: datetime) -> int:
    return (parse_instant(value) - _EPOCH) // timedelta(milliseconds=1)


def utcnow_iso() -> str:
    return format_instant(utcnow())


def _validate_optional(value: datetime | JsonValue) -> datetime | None:
    return None if value is None else parse_instant(value)


INSTANT_VALIDATOR = BeforeValidator(_validate_optional)
Instant = Annotated[datetime, INSTANT_VALIDATOR]


def parse_utc_input(value: datetime | JsonValue) -> datetime:
    """UI передаёт UTC. Проверяем исходное смещение до нормализации."""
    if isinstance(value, str) and not value.endswith(("Z", "+00:00")):
        raise ValueError("Expected UTC timestamp")
    if isinstance(value, datetime) and value.utcoffset() != timedelta(0):
        raise ValueError("Expected UTC timestamp")
    return parse_instant(value)


UTCInput = Annotated[datetime, BeforeValidator(parse_utc_input)]
# Только для границ с фиксированным текстовым контрактом (Redis, JSON, SQLite).
InstantText = Annotated[StrictStr, AfterValidator(format_instant)]


def time_zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ValueError, ZoneInfoNotFoundError) as exc:
        raise ValueError("Unknown IANA timezone") from exc


def _zone_name(name: str) -> str:
    return time_zone(name).key


TimeZoneName = Annotated[str, AfterValidator(_zone_name)]


def resolve_local(value: datetime, zone: str) -> datetime:
    """Граница локального ввода. Только единственный обратимый момент допустим."""
    if value.tzinfo is not None:
        raise ValueError("Local input already has an offset")
    tz = time_zone(zone)
    instants: set[datetime] = set()
    for fold in (0, 1):
        candidate = datetime.combine(value.date(), value.time(), tzinfo=tz).replace(fold=fold)
        instant = parse_instant(candidate)
        local = instant.astimezone(tz)
        if local.date() == value.date() and local.time() == value.time():
            instants.add(instant)
    if len(instants) != 1:
        raise ValueError("Ambiguous or nonexistent local time requires an explicit correction")
    return instants.pop()
