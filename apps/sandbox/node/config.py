"""Конфигурация code-runner-node."""

from __future__ import annotations

from core.config import BaseSettings
from core.config.service_settings import ServiceSettingsCache


class SandboxNodeSettings(BaseSettings):
    """Настройки Node.js sandbox runner."""


_settings_cache = ServiceSettingsCache("sandbox", SandboxNodeSettings)
get_sandbox_node_settings = _settings_cache.get
reset_sandbox_node_settings = _settings_cache.reset
