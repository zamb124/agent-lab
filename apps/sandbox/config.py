"""Конфигурация процесса sandbox."""

from __future__ import annotations

from core.config import BaseSettings
from core.config.service_settings import ServiceSettingsCache


class SandboxSettings(BaseSettings):
    """Настройки супервизора исполнения."""


_settings_cache = ServiceSettingsCache("sandbox", SandboxSettings)
get_sandbox_settings = _settings_cache.get
reset_sandbox_settings = _settings_cache.reset
