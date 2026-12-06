"""Конфигурация code-runner-python."""

from __future__ import annotations

from core.config import BaseSettings
from core.config.service_settings import ServiceSettingsCache


class SandboxPythonSettings(BaseSettings):
    """Настройки Python sandbox runner."""


_settings_cache = ServiceSettingsCache("sandbox", SandboxPythonSettings)
get_sandbox_python_settings = _settings_cache.get
reset_sandbox_python_settings = _settings_cache.reset
