"""Базы, в которых живут таблицы полос: полоса лежит в той же базе, что и её данные."""

from __future__ import annotations

SUPPORT_LANE_DATABASES: tuple[str, ...] = ("sync", "worktracker")
LANE_DATABASES: tuple[str, ...] = ("stock", *SUPPORT_LANE_DATABASES)
