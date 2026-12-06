"""Конфигурация code-runner-csharp."""

from __future__ import annotations

from core.config import BaseSettings
from core.config.service_settings import ServiceSettingsCache


class SandboxCsharpSettings(BaseSettings):
    """Настройки C# sandbox runner."""


_settings_cache = ServiceSettingsCache("sandbox", SandboxCsharpSettings)
get_sandbox_csharp_settings = _settings_cache.get
reset_sandbox_csharp_settings = _settings_cache.reset
