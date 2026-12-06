"""Конфигурация фермы code_agent (workload guest)."""

from __future__ import annotations

from core.config import BaseSettings
from core.config.service_settings import ServiceSettingsCache


class SandboxGuestSettings(BaseSettings):
    """Настройки фермы code_agent."""


_settings_cache = ServiceSettingsCache("sandbox", SandboxGuestSettings)
get_sandbox_guest_settings = _settings_cache.get
reset_sandbox_guest_settings = _settings_cache.reset
