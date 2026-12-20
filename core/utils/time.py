"""Момент времени платформы. В домене UTC, в JSON RFC 3339 с Z."""

import re
from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AfterValidator, BeforeValidator, StrictStr, WithJsonSchema

from core.types import JsonValue

_STAMP = (
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T(?:[01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]"
    r"(?:[.][0-9]{1,6})?"
)
_UTC_SUFFIX = r"(?:Z|[+]00:00)"
# -00:00 means an unknown offset. Exclude it in the contract as well as at runtime.
_KNOWN_SUFFIX = (
    r"(?:Z|[+](?:[01][0-9]|2[0-3]):[0-5][0-9]"
    r"|-(?:0[1-9]|1[0-9]|2[0-3]):[0-5][0-9]|-00:(?:0[1-9]|[1-5][0-9]))"
)
_RFC3339 = re.compile(_STAMP + _KNOWN_SUFFIX)


def _schema(suffix: str, mode: Literal["validation", "serialization"]) -> WithJsonSchema:
    return WithJsonSchema(
        {"type": "string", "format": "date-time", "pattern": "^" + _STAMP + suffix + "$"},
        mode=mode,
    )


_SOURCE_SCHEMA = _schema(_KNOWN_SUFFIX, "validation")
_UI_SCHEMA = _schema(_UTC_SUFFIX, "validation")
_WIRE_SCHEMA = _schema("Z", "serialization")


def utcnow() -> datetime:
    return datetime.now(UTC)


def parse_instant(value: datetime | JsonValue) -> datetime:
    """Проверить исходный тип до автоматического разбора epoch в Pydantic."""
    if isinstance(value, str):
        if not _RFC3339.fullmatch(value):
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


def epoch_microseconds(value: datetime) -> int:
    return (parse_instant(value) - _EPOCH) // timedelta(microseconds=1)


def utcnow_iso() -> str:
    return format_instant(utcnow())


def _validate_optional(value: datetime | JsonValue) -> datetime | None:
    return None if value is None else parse_instant(value)


INSTANT_VALIDATOR = BeforeValidator(_validate_optional)
Instant = Annotated[datetime, INSTANT_VALIDATOR, _SOURCE_SCHEMA, _WIRE_SCHEMA]


def parse_utc_input(value: datetime | JsonValue) -> datetime:
    """UI передаёт UTC. Проверяем исходное смещение до нормализации."""
    if isinstance(value, str) and not value.endswith(("Z", "+00:00")):
        raise ValueError("Expected UTC timestamp")
    if isinstance(value, datetime) and value.utcoffset() != timedelta(0):
        raise ValueError("Expected UTC timestamp")
    return parse_instant(value)


UTCInput = Annotated[datetime, BeforeValidator(parse_utc_input), _UI_SCHEMA, _WIRE_SCHEMA]
# Только для границ с фиксированным текстовым контрактом (Redis, JSON, SQLite).
InstantText = Annotated[StrictStr, AfterValidator(format_instant), _SOURCE_SCHEMA, _WIRE_SCHEMA]


def time_zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ValueError, ZoneInfoNotFoundError) as exc:
        raise ValueError("Unknown IANA timezone") from exc


def _zone_name(name: str) -> str:
    return time_zone(name).key


TimeZoneName = Annotated[str, AfterValidator(_zone_name)]


def parse_calendar_day(value: date | JsonValue) -> date:
    """Календарный день, без времени, смещения и недельного номера ISO."""
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("Expected YYYY-MM-DD")
    return date.fromisoformat(value)


def _calendar_day_text(value: str) -> str:
    _ = parse_calendar_day(value)
    return value


CalendarDay = Annotated[date, BeforeValidator(parse_calendar_day)]
CalendarDayText = Annotated[StrictStr, AfterValidator(_calendar_day_text)]


def parse_calendar_instant(value: str, zone: str | None) -> datetime:
    """Протокол календаря задаёт либо явное смещение, либо локальное время и TZID."""
    if zone and re.fullmatch(_STAMP, value):
        return resolve_local(datetime.fromisoformat(value), zone)
    return parse_instant(value)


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


def day_start(day: date, zone: str) -> datetime:
    """Первый момент местной даты, даже при пропуске или повторе полуночи."""
    tz = time_zone(zone)
    midnight = datetime.combine(day, time.min, tzinfo=tz)
    first = parse_instant(midnight)
    local = first.astimezone(tz)
    if local.date() == day and local.time() == time.min:
        return first
    # Полночь внутри пропуска. Смещения по обе стороны дают границы перехода.
    left = parse_instant(midnight.replace(fold=1))
    right = first
    while right - left > timedelta.resolution:
        middle = left + (right - left) // 2
        if middle.astimezone(tz).date() < day:
            left = middle
        else:
            right = middle
    if right.astimezone(tz).date() != day:
        raise ValueError("Skipped calendar date")
    return right
