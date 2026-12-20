"""Журнал согласия на cookie. Таблица ``cookie_consents`` в ``platform_shared``."""

from __future__ import annotations

from datetime import datetime
from typing import ClassVar

from oxyde import Field as DbField
from oxyde import Index
from pydantic import BaseModel, ConfigDict, Field, field_validator

from apps.frontend.cookie_consent import CookieConsentDecision, CookieConsentLocale
from core.models.platform_model import PlatformModel, instant_field


class CookieConsentCreateBody(BaseModel):
    """Тело публичной записи согласия на аналитические cookie."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    decision: CookieConsentDecision
    analytics_allowed: bool
    consent_text_version: str = Field(min_length=1)
    locale: CookieConsentLocale
    supersedes_cookie_consent_id: str | None = None

    @field_validator("supersedes_cookie_consent_id")
    @classmethod
    def supersedes_id_non_empty(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if value.strip() == "":
            raise ValueError("supersedes_cookie_consent_id must be non-empty when set")
        return value.strip()


class CookieConsentRecord(PlatformModel):
    """Журнал согласия на cookie. Таблица ``cookie_consents`` в ``platform_shared``."""

    __database_alias__: ClassVar[str | None] = "shared"
    __global_model__: ClassVar[bool] = True
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    cookie_consent_id: str = DbField(db_pk=True, max_length=36)

    class Meta:
        is_table: bool = True
        table_name: str = "cookie_consents"
        indexes: list[Index] = [Index(("apex_domain", "created_at"))]

    created_at: datetime = instant_field(db_index=True)
    brand_host: str = DbField(max_length=255)
    apex_domain: str = DbField(max_length=255)
    decision: CookieConsentDecision = DbField()
    analytics_allowed: bool = DbField()
    consent_text_version: str = DbField(max_length=64)
    locale: CookieConsentLocale = DbField()
    request_id: str = DbField(max_length=128)
    user_agent: str = DbField(max_length=512)
    ip_hash: str = DbField(max_length=64)
    supersedes_cookie_consent_id: str | None = DbField(default=None, max_length=36)
