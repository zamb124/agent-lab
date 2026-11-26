"""Таблицы platform_realtime: одна таблица — один модуль."""

from apps.realtime.models.platform_event_log import PlatformEventLog

__all__ = ["PlatformEventLog"]
