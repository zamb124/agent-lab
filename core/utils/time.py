"""Текущее время платформы: всегда aware UTC."""

from datetime import UTC, datetime


def utcnow() -> datetime:
    return datetime.now(UTC)


def utcnow_iso() -> str:
    return utcnow().isoformat()


def ensure_utc(value: datetime) -> datetime:
    """База возвращает UTC без смещения, внешние календари могут указывать свой пояс."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)
