"""
Модели данных для Frontend сервиса
"""
import re
from typing import ClassVar, Literal, Self, override

from pydantic import UUID4, BaseModel, ConfigDict, Field, field_validator, model_validator

from apps.frontend.models.cookie_consent import (
    CookieConsentCreateBody as CookieConsentCreateBody,
)
from apps.frontend.models.cookie_consent import (
    CookieConsentRecord as CookieConsentRecord,
)
from apps.frontend.seo.pages import ProductKey
from core.ai.company_settings import CapabilityLiteral
from core.ai.llm_config import LLMCallConfig
from core.billing.router import RouterDailyBudget
from core.billing.settlement_rules import SettlementRulesDocument
from core.config.models import LegalConfig, PublicSiteConfig
from core.models.api_key import ApiKeyRecord
from core.models.base import StrictBaseModel
from core.models.router_key import MAX_ROUTER_OFFERS, RouterKeyPolicy, RouterOfferId
from core.models.sandbox_month import SandboxAllowance
from core.tracing.models import Span
from core.types import JsonObject
from core.utils.time import Instant, InstantText


class ApiKeyCreate(StrictBaseModel):
    """Запрос на создание API ключа"""
    name: str = Field(description="Название ключа")
    scopes: list[str] = Field(description="Разрешения")
    router_policy: RouterKeyPolicy | None = None
    router_issuance_id: UUID4 | None = None
    router_offers: list[RouterOfferId] | None = Field(default=None, min_length=1, max_length=MAX_ROUTER_OFFERS)


class ApiKeyUpdate(BaseModel):
    """Запрос на обновление API ключа"""
    name: str = Field(description="Новое название ключа")


class RouterKeyPause(StrictBaseModel):
    paused: bool = Field(strict=True)
    revision: int = Field(strict=True, ge=0)


class RouterKeyRotation(StrictBaseModel):
    mode: Literal["immediate", "hour", "day", "finish"]
    revision: int = Field(strict=True, ge=0)


class ApiKeyListItem(BaseModel):
    """Публичные поля одной записи для списка и подтверждений команд."""
    key_id: str
    name: str
    key_prefix: str
    paused: bool
    revision: int
    scopes: list[str]
    router_policy: RouterKeyPolicy | None = None
    router_budget: RouterDailyBudget | None = None
    created_at: Instant
    last_used: Instant | None
    previous_valid_until: Instant | None = None
    previous_last_used: Instant | None = None


class ApiKeyRotated(ApiKeyListItem):
    secret: str | None


class ApiKeyCreated(ApiKeyListItem):
    """Секрет возвращается только при создании."""
    secret: str | None
    message: str = "Сохраните секрет, он больше не будет показан"

    @classmethod
    def from_record(cls, record: ApiKeyRecord, secret: str | None) -> Self:
        public = record.model_dump(include=set(ApiKeyListItem.model_fields))
        result = cls.model_validate({**public, "secret": secret})
        if secret is None:
            result.message = "Ключ уже создан. Повторный показ секрета невозможен."
        elif result.router_policy and result.router_policy.billing_mode == "managed":
            # A newly issued key has no operations. Avoid a fallible read after the one-time issuance.
            _, reset = RouterDailyBudget.window(record.created_at)
            result.router_budget = RouterDailyBudget.from_totals(result.router_policy.daily_limit_rub, reset)
        return result


class TeamMemberUpdate(BaseModel):
    """Обновление участника"""
    roles: list[str] = Field(description="Новые роли")


class TeamMemberRoleUpdateResponse(BaseModel):
    """Результат изменения ролей участника."""

    success: bool = True
    user_id: str
    roles: list[str]


class TeamMemberRemoveResponse(BaseModel):
    """Результат удаления участника из компании."""

    success: bool = True
    message: str


class CompanySettingsUpdate(BaseModel):
    """Обновление базовых настроек компании.

    AI-провайдеры конфигурируются отдельным CRUD-роутером ``/ai-providers``
    (см. core.ai.company_settings).
    """

    name: str | None = Field(default=None, description="Название компании")
    monthly_budget: float | None = Field(default=None, description="Месячный лимит")
    metadata: JsonObject | None = Field(default=None, description="Дополнительные данные")


class CompanySettingsResponse(BaseModel):
    """Текущие базовые настройки активной компании."""

    can_view_provider_balances: bool

    company_id: str
    name: str
    subdomain: str | None
    owner_user_id: str | None
    status: str
    monthly_budget: float
    tariff_plan: str
    created_at: InstantText
    metadata: JsonObject


class CompanySettingsUpdatedCompany(BaseModel):
    """Изменяемая часть настроек компании после PATCH."""

    name: str
    monthly_budget: float
    metadata: JsonObject


class CompanySettingsUpdateResponse(BaseModel):
    """Результат обновления настроек компании."""

    success: bool = True
    message: str
    company: CompanySettingsUpdatedCompany


# === Landing lead requests ===


class LeadCreateBody(BaseModel):
    """Публичная заявка с лендинга."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    contact_name: str = Field(min_length=1, max_length=200)
    email: str | None = Field(default=None, max_length=320)
    phone: str | None = Field(default=None, max_length=64)
    organization_name: str | None = Field(default=None, max_length=200)
    comment: str | None = Field(default=None, max_length=4000)
    job_title: str | None = Field(default=None, max_length=200)
    headcount_range: Literal["1_49", "50_199", "200_499", "500_plus"] | None = None
    interested_products: list[ProductKey] = Field(min_length=1)
    cookie_consent_id: str | None = Field(default=None, min_length=1, max_length=36)
    utm_source: str | None = Field(default=None, max_length=200)
    utm_medium: str | None = Field(default=None, max_length=200)
    utm_campaign: str | None = Field(default=None, max_length=200)
    utm_term: str | None = Field(default=None, max_length=200)
    utm_content: str | None = Field(default=None, max_length=200)
    referer_host: str | None = Field(default=None, max_length=200)
    landing_path: str | None = Field(default=None, max_length=500)

    @field_validator(
        "email",
        "phone",
        "organization_name",
        "comment",
        "job_title",
        "utm_source",
        "utm_medium",
        "utm_campaign",
        "utm_term",
        "utm_content",
        "referer_host",
        "landing_path",
    )
    @classmethod
    def normalize_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if normalized == "":
            return None
        return normalized

    @field_validator("email")
    @classmethod
    def validate_email_optional(cls, value: str | None) -> str | None:
        if value is None:
            return None
        email_regex = r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$"
        if not re.match(email_regex, value):
            raise ValueError("Invalid email format")
        return value

    @field_validator("phone")
    @classmethod
    def validate_phone_optional(cls, value: str | None) -> str | None:
        if value is None:
            return None
        phone_digits = "".join(ch for ch in value if ch.isdigit())
        if len(phone_digits) < 10:
            raise ValueError("Invalid phone format")
        return value

    @model_validator(mode="after")
    def require_email_or_phone(self) -> Self:
        if self.email is None and self.phone is None:
            raise ValueError("Provide email or phone")
        return self


class LeadCreateResponse(BaseModel):
    """Результат приема публичной заявки."""

    success: bool = True
    message: str
    lead_request_id: str


# === Public site ===


class PublicSiteBundle(BaseModel):
    """Публичная конфигурация лендинга."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    legal: LegalConfig
    marketing: PublicSiteConfig
    cookie_consent_text_version: str
    analytics_configured: bool


class PublicBlogCard(BaseModel):
    """Карточка публичной статьи блога."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    slug: str = Field(min_length=1)
    title_ru: str = Field(min_length=1)
    title_en: str = Field(min_length=1)
    summary_ru: str = Field(min_length=1)
    summary_en: str = Field(min_length=1)
    cover: str | None = None


class PublicBlogPost(PublicBlogCard):
    """Полная публичная статья блога."""

    body_ru: str = Field(min_length=1)
    body_en: str = Field(min_length=1)


class PublicBlogListResponse(BaseModel):
    """Список публичных статей блога."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    items: tuple[PublicBlogCard, ...]


class PublicStartupCard(BaseModel):
    """Карточка продукта для внешних каталогов."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1)
    tagline_ru: str = Field(min_length=1)
    tagline_en: str = Field(min_length=1)
    website_url: str = Field(min_length=1)
    products: tuple[str, ...] = Field(min_length=1)
    deployment_modes: tuple[Literal["cloud", "hybrid", "on-premise"], ...]
    logo_url: str = Field(min_length=1)


class LandingDemoSpec(BaseModel):
    """Seed-контракт публичного демо-агента лендинга."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    embed_id: str = Field(min_length=1)
    flow_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    assistant_title: str = Field(min_length=1)
    sort: int
    image: str = Field(min_length=1)
    guest_max_user_messages: int = Field(default=5, ge=1)


# === AI providers (capabilities + custom OpenAI-compatible) ===


class AIProvidersCapabilityUpdate(BaseModel):
    """PUT /api/settings/ai-providers/{capability}: задать override capability компании.

    - ``enabled=false`` отключает rerank; включённые capability используют
      платформенный provider capability или ``custom:<id>``;
      для voice — литералы провайдеров речи или ``custom:<id>`` (кроме VAD).
    - ``api_key`` (plaintext) шифруется на сервере; для ``custom:<id>`` не используется
      (ключ в custom-провайдере).
    """

    enabled: bool | None = None
    provider: str | None = Field(default=None, min_length=1)
    connection_ref: str | None = Field(default=None, description="Company connection ID, empty string for platform billing")
    api_key: str | None = None
    base_url: str | None = None
    folder_id: str | None = None
    extra_request_headers: dict[str, str] | None = None
    model: str | None = None
    dimension: int | None = Field(default=None, gt=0)
    mrl_output_dimension: int | None = Field(default=None, gt=0)
    fallback_models: list[LLMCallConfig] | None = None
    voice: str | None = None
    language: str | None = None
    sample_rate: int | None = None
    response_format: Literal["wav", "mp3", "ogg", "pcm", "lpcm"] | None = None


class CustomProviderCreate(BaseModel):
    """POST /api/settings/ai-providers/custom: создание custom OpenAI-compatible провайдера."""

    id: str = Field(min_length=1, max_length=32)
    label: str = Field(min_length=1, max_length=128)
    base_url: str
    api_key: str
    extra_request_headers: dict[str, str] | None = None
    extra_request_body: JsonObject | None = None
    rerank_path: str | None = None
    capabilities: list[CapabilityLiteral] = Field(default_factory=list)
    model_by_capability: dict[str, str] = Field(default_factory=dict)


class CustomProviderUpdate(BaseModel):
    """PATCH /api/settings/ai-providers/custom/{id}."""

    label: str | None = Field(default=None, min_length=1, max_length=128)
    base_url: str | None = None
    api_key: str | None = None
    extra_request_headers: dict[str, str] | None = None
    extra_request_body: JsonObject | None = None
    rerank_path: str | None = None
    capabilities: list[CapabilityLiteral] | None = None
    model_by_capability: dict[str, str] | None = None


class ServiceStatus(BaseModel):
    """Статус микросервиса"""

    name: str
    status: Literal["healthy", "unhealthy", "unknown"]
    url: str
    response_time: float | None = None


class BillingSubscription(BaseModel):
    """Информация о подписке"""
    can_topup: bool
    needs_receipt_email: bool = False
    can_invoice: bool = False
    can_change_plan: bool
    plan: str
    balance: float
    available_balance: float
    router_held: float
    monthly_budget: float
    current_month_spent: float
    billing_period_start: Instant
    sandbox: SandboxAllowance


class BillingUsageResourceBucket(BaseModel):
    cost: float
    calls: int


class BillingUsageUserBucket(BillingUsageResourceBucket):
    user_name: str | None = None


class BillingUsage(BaseModel):
    """Статистика использования"""
    total_cost: float
    total_calls: int
    by_resource: dict[str, BillingUsageResourceBucket]
    by_user: dict[str, BillingUsageUserBucket]


class BillingHistoryRequest(StrictBaseModel):
    offset: int = Field(default=0, ge=0, le=2_147_483_647)


class ChangePlanRequest(BaseModel):
    """Запрос на смену тарифа"""
    plan: str = Field(description="Новый тарифный план")


class BillingPlanChangeResponse(BaseModel):
    """Результат смены тарифного плана компании."""

    success: bool
    plan: str
    message: str


class PlatformTracingFacetItem(BaseModel):
    """Одна подсказка с id для фильтра и человекочитаемой подписью."""

    value: str
    label: str


class PlatformTracingFacetsResponse(BaseModel):
    """Подсказки для автокомплита (distinct значения)."""

    items: list[str]


class PlatformTracingFacetItemsResponse(BaseModel):
    """Подсказки company/user: value = id, label = имя + короткий id."""

    items: list[PlatformTracingFacetItem]


class PlatformTracingSpanItem(Span):
    """Span для админского API с человекочитаемым enrichment."""

    company_name: str | None = None
    user_display_name: str | None = None

    @classmethod
    def from_trace_span(
        cls,
        span: Span,
        *,
        company_name: str | None,
        user_display_name: str | None,
    ) -> "PlatformTracingSpanItem":
        item = cls.model_validate(span.model_dump(include=set(Span.model_fields)))
        item.company_name = company_name
        item.user_display_name = user_display_name
        return item

    @override
    def to_json_object(self) -> JsonObject:
        payload = super().to_json_object()
        payload["company_name"] = self.company_name
        payload["user_display_name"] = self.user_display_name
        return payload




class PlatformBillingPricesResponse(BaseModel):
    """Эффективный прайс (конфиг + override) и сырой override из shared storage."""

    static_base: dict[str, dict[str, float]]
    effective: dict[str, dict[str, float]]
    storage_override: dict[str, dict[str, float]] | None = None


class PlatformBillingSettlementRulesResponse(BaseModel):
    """Документ правил span settlement (JSON)."""

    document: SettlementRulesDocument


class PlatformBillingCompanyPricesResponse(BaseModel):
    """Эффективный прайс для компании с учетом override и тарифного множителя."""

    company_id: str
    static_base: dict[str, dict[str, float]]
    effective: dict[str, dict[str, float]]
    unit_effective: dict[str, dict[str, float]] | None = None
    tariff_plan: str | None = None
    tariff_multipliers: dict[str, dict[str, float]] = Field(default_factory=dict)
    managed_usd_multiplier: float | None = None
    storage_override: dict[str, dict[str, float]] | None = None


class PlatformBillingCompanyResolveResponse(BaseModel):
    """Разрешение ввода (company_id или subdomain/slug) в company_id для админки биллинга."""

    company_id: str
    name: str
    subdomain: str | None = None


class PlatformBillingCompanyOverviewItem(BaseModel):
    """Строка сводки по компании для таблицы админки биллинга."""

    company_id: str
    name: str
    subdomain: str | None = None
    system_access: Literal["unavailable", "available", "member"]
    status: str
    tariff_plan: str
    balance: float
    monthly_budget: float
    current_month_spent: float


class PlatformBillingBalanceGrantRequest(BaseModel):
    """Начисление гранта на баланс (только компания system)."""

    operation_id: UUID4
    company_id: str = Field(min_length=1, description="ID компании-получателя")
    amount: float = Field(
        ge=0.01,
        le=10_000_000.0,
        multiple_of=0.01,
        description="Сумма в RUB",
    )
    note: str | None = Field(
        default=None,
        max_length=2000,
        description="Комментарий к гранту (аудит)",
    )


class PlatformBillingBalanceGrantResponse(BaseModel):
    """Результат начисления гранта."""

    transaction_id: str
    company_id: str
    amount: float
    balance: float
