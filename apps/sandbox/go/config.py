"""Конфигурация code-runner-go."""

from __future__ import annotations

from core.config import BaseSettings
from core.config.service_settings import ServiceSettingsCache


class SandboxGoSettings(BaseSettings):
    """Настройки Go sandbox runner."""


_settings_cache = ServiceSettingsCache("sandbox", SandboxGoSettings)
get_sandbox_go_settings = _settings_cache.get
reset_sandbox_go_settings = _settings_cache.reset
