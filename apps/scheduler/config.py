"""Конфигурация scheduler сервиса."""


from pydantic import Field

from core.config import BaseSettings
from core.config.service_settings import ServiceSettingsCache


class SchedulerSettings(BaseSettings):
    """Настройки scheduler сервиса."""

    memory_bank_refresh_cron: str = Field(
        default="*/5 * * * *", description="Сверка выпусков системных банков памяти, UTC"
    )


_settings_cache = ServiceSettingsCache("scheduler", SchedulerSettings)
get_scheduler_settings = _settings_cache.get
reset_scheduler_settings = _settings_cache.reset
