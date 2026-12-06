"""Конфигурация capability-gateway."""

from __future__ import annotations

from core.config import BaseSettings
from core.config.service_settings import ServiceSettingsCache


class SandboxCapabilitySettings(BaseSettings):
    """Настройки trusted capability gateway."""


_settings_cache = ServiceSettingsCache("sandbox", SandboxCapabilitySettings)
get_sandbox_capability_settings = _settings_cache.get
reset_sandbox_capability_settings = _settings_cache.reset
