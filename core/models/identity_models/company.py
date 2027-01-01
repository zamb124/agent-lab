"""Таблица идентичности."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import datetime
from decimal import Decimal
from typing import ClassVar, Self, override

from oxyde import Field as DbField
from oxyde import Index, atomic, execute_raw
from oxyde.queries.base import SupportsExecute
from pydantic import BaseModel, Field

from core.models.balance_entry import BalanceEntry
from core.models.billing_models import TariffPlan
from core.models.embedding_space import EmbeddingSpace
from core.models.identity_models.contracts import AI_PROVIDERS_METADATA_KEY, SYSTEM_COMPANY_ID
from core.models.platform_model import PlatformModel, instant_field, numeric_field
from core.pagination import OffsetPage
from core.types import JsonObject, parse_json_object, require_json_object
from core.utils.time import utcnow


class CompanyDirectoryEntry(BaseModel):
    company_id: str
    name: str
    subdomain: str | None


class CompanyOwnerEntry(BaseModel):
    company_id: str
    owner_user_id: str | None


class Company(PlatformModel):
    """Компания. Глобальная таблица ``companies`` в ``platform_shared``.

    ``members`` — JSON-поле этой модели: состав ролей читается вместе с компанией.
    """

    __database_alias__: ClassVar[str | None] = "shared"
    __global_model__: ClassVar[bool] = True

    company_id: str = DbField(
        db_pk=True,
        title="ID компании",
        description="Уникальный ID компании",
        json_schema_extra={"readonly": True},
    )

    class Meta:
        is_table: bool = True
        table_name: str = "companies"
        indexes: list[Index] = [
            Index(["subdomain"], unique=True, where="subdomain IS NOT NULL"),
        ]

    name: str = DbField(
        title="Название",
        description="Название компании",
        json_schema_extra={"placeholder": "Моя компания"},
    )
    subdomain: str | None = DbField(
        default=None,
        title="Поддомен",
        description="Поддомен компании (company.linnex.io)",
        json_schema_extra={"groups": {"admin": {"readonly": False}, "user": {"readonly": True}}},
    )
    owner_user_id: str | None = Field(
        default=None,
        title="Владелец",
        description="ID пользователя-владельца компании",
        json_schema_extra={"groups": {"admin": {"readonly": False}, "user": {"readonly": True}}},
    )
    members: dict[str, list[str]] = Field(
        default_factory=dict,
        title="Участники",
        description="user_id -> [role1, role2]",
        json_schema_extra={"groups": {"admin": {"readonly": False}, "user": {"readonly": True}}},
    )
    status: str = Field(
        default="active",
        title="Статус",
        description="Статус компании (active, suspended)",
        json_schema_extra={
            "groups": {"admin": {"editable_in_table": True}, "user": {"readonly": True}}
        },
    )
    metadata: JsonObject = Field(
        default_factory=dict,
        title="Метаданные",
        description="Дополнительные данные компании",
        json_schema_extra={"groups": {"admin": {"readonly": False}, "user": {"readonly": True}}},
    )
    tariff_plan: TariffPlan = Field(
        default=TariffPlan.FREE,
        title="Тарифный план",
        description="Тарифный план компании (free, basic, premium, enterprise)",
        json_schema_extra={"groups": {"admin": {"readonly": False}, "user": {"readonly": True}}},
    )
    balance_version: int = DbField(default=0, db_type="BIGINT", json_schema_extra={"readonly": True})
    balance: Decimal = numeric_field(
        default=Decimal(50),
        title="Баланс",
        description="Баланс компании в RUB; отрицательное значение — задолженность после списаний",
        json_schema_extra={"readonly": True},
    )
    monthly_budget: float = Field(
        default=0.0,
        title="Месячный лимит",
        description="Месячное самоограничение в RUB (0 = без самоограничения)",
        ge=0.0,
        json_schema_extra={"groups": {"admin": {"readonly": False}, "user": {"readonly": True}}},
    )
    current_month_spent: Decimal = numeric_field(
        default=Decimal(0),
        title="Потрачено в месяце",
        description="Потрачено компанией в текущем месяце в RUB",
        ge=0.0,
        json_schema_extra={"readonly": True},
    )
    billing_period_start: datetime = instant_field(
        default_factory=lambda: utcnow().replace(
            day=1, hour=0, minute=0, second=0, microsecond=0
        ),
        title="Начало расчетного периода",
        description="Начало текущего расчетного периода",
        json_schema_extra={"readonly": True},
    )
    created_at: datetime = instant_field(
        default_factory=utcnow,
        title="Создана",
        description="Время создания компании",
        json_schema_extra={"readonly": True},
    )
    updated_at: datetime = instant_field(
        default_factory=utcnow,
        title="Обновлена",
        description="Время последнего обновления",
        json_schema_extra={"readonly": True},
    )

    _FINANCIAL_FIELDS: ClassVar[frozenset[str]] = frozenset({"balance", "current_month_spent", "billing_period_start", "balance_version"})

    @override
    async def save(
        self,
        *,
        client: SupportsExecute | None = None,
        using: str | None = None,
        update_fields: Iterable[str] | None = None,
    ) -> Self:
        """A profile snapshot must never overwrite concurrent ledger or usage updates."""
        fields = (
            type(self).model_fields.keys() - self._FINANCIAL_FIELDS - {"company_id"}
            if update_fields is None else tuple(update_fields)
        )
        if self._FINANCIAL_FIELDS.intersection(fields):
            raise ValueError("Financial fields cannot be changed through Company.save")
        return await super().save(client=client, using=using, update_fields=fields)

    @classmethod
    async def list_after_by_company_id_asc(cls, after: str, *, limit: int) -> list[CompanyOwnerEntry]:
        """Окно после стабильного ключа для межсервисных сверок."""
        if limit < 1:
            raise ValueError("limit must be >= 1")
        rows = await execute_raw(
            """
            SELECT company_id, owner_user_id FROM companies
             WHERE company_id COLLATE "C" > $1
             ORDER BY company_id COLLATE "C" ASC LIMIT $2
            """,
            [after, limit], using="shared",
        )
        return [CompanyOwnerEntry.model_validate(row) for row in rows]

    @classmethod
    async def search_directory_by_relevance_asc(cls, query: str, *, limit: int) -> list[CompanyDirectoryEntry]:
        """Search public directory columns only. Treat %, _ and other input as literal text."""
        rows = await execute_raw(
            """
            SELECT company_id, name, subdomain FROM companies
             WHERE $1 = '' OR strpos(lower(company_id), lower($1)) > 0
                OR strpos(lower(subdomain), lower($1)) > 0 OR strpos(lower(name), lower($1)) > 0
             ORDER BY CASE
                WHEN lower(company_id) = lower($1) OR lower(subdomain) = lower($1) THEN 0
                WHEN lower(name) = lower($1) THEN 1
                WHEN starts_with(lower(name), lower($1)) OR starts_with(lower(subdomain), lower($1)) THEN 2
                ELSE 3 END, lower(name), company_id
             LIMIT $2
            """,
            [query.strip(), limit], using="shared",
        )
        return [CompanyDirectoryEntry.model_validate(row) for row in rows]

    @classmethod
    async def page_named_after_system_by_name_and_company_id_asc(
        cls, *, limit: int, offset: int, company_id: str | None = None,
    ) -> OffsetPage[Company]:
        """Окно компаний: при offset 0 первой идёт system, дальше ORDER BY name ASC, company_id ASC. limit < 1, offset < 0 и отсутствие system — ValueError."""
        if limit < 1:
            raise ValueError("limit must be >= 1")
        if offset < 0:
            raise ValueError("offset must be >= 0")
        if company_id is not None:
            company = await cls.get(company_id)
            return OffsetPage[Company](
                items=[company] if company is not None and offset == 0 else [],
                total=int(company is not None), limit=limit, offset=offset,
            )
        system = await cls.get(SYSTEM_COMPANY_ID)
        if system is None:
            raise ValueError("system company is required")
        total = await cls.count_all()
        if offset == 0:
            head = [system]
            rest_offset = 0
            rest_limit = limit - 1
        else:
            head = []
            rest_offset = offset - 1
            rest_limit = limit
        rest: list[Company] = []
        if rest_limit > 0:
            fetched = await (
                cls.objects.exclude(company_id=SYSTEM_COMPANY_ID)
                .order_by("name", "company_id")
                .limit(rest_limit)
                .offset(rest_offset)
                .all()
            )
            rest = [Company.model_validate(row) for row in fetched]
        items = [Company.model_validate(row) for row in head]
        items.extend(rest)
        return OffsetPage[Company](items=items, total=total, limit=limit, offset=offset)

    @classmethod
    async def embedding_space_overrides(cls) -> dict[str, str]:
        """Проекция для отбора stale-чанков. Не загружает ключи или остальные настройки."""
        rows = await execute_raw(
            """
            SELECT company_id, metadata #>> '{ai_providers,embedding,provider}' AS provider,
                   metadata #>> '{ai_providers,embedding,model}' AS model,
                   metadata #> '{ai_providers,embedding,dimension}' AS dimension,
                   metadata #> '{ai_providers,embedding,mrl_output_dimension}' AS mrl_output_dimension
            FROM companies
            WHERE metadata #>> '{ai_providers,embedding,model}' IS NOT NULL
            """,
            [],
            using="shared",
        )
        spaces: dict[str, str] = {}
        for row in rows:
            entry = dict(require_json_object(row, "company embedding target"))
            cid = entry.pop("company_id")
            if not isinstance(cid, str):
                raise ValueError("Invalid company embedding target")
            spaces[cid] = EmbeddingSpace.model_validate(entry).space_id
        return spaces

    @classmethod
    async def directory_by_ids(cls, company_ids: Sequence[str]) -> dict[str, CompanyDirectoryEntry]:
        """Load only display and routing fields, without rosters or billing data."""
        if not company_ids:
            return {}
        rows = await cls.objects.filter(company_id__in=list(company_ids)).values("company_id", "name", "subdomain").all()
        entries = (CompanyDirectoryEntry.model_validate(row) for row in rows)
        return {entry.company_id: entry for entry in entries}

    @classmethod
    async def create(cls, company: Self) -> Self:
        """Insert only. A concurrent creator must never replace membership or owner."""
        return await cls.objects.create(instance=company)

    @classmethod
    async def record_initialization(
        cls, company_id: str, status: str, error_details: JsonObject | None = None,
        *, progress: JsonObject | None = None,
    ) -> Self | None:
        """Wait for activation to commit. A task may never replace concurrent account or billing changes."""
        async with atomic(using="shared"):
            current = await cls.objects.filter(company_id=company_id).for_update().get_or_none()
            if current is None or current.status != "active":
                return None
            metadata = dict(current.metadata)
            metadata["initialization_status"] = status
            if status == "completed":
                _ = metadata.pop("initialization_progress", None)
            elif progress is not None:
                metadata["initialization_progress"] = dict(progress)
            if error_details is None:
                _ = metadata.pop("initialization_error", None)
            else:
                metadata["initialization_error"] = error_details
            current.metadata = metadata
            _ = await current.save(update_fields=["metadata"])
            return current

    @classmethod
    async def finish_provisioning(cls, company_id: str) -> bool:
        updated = await cls.objects.filter(company_id=company_id, status="provisioning").update(status="active")
        return updated == 1

    @classmethod
    async def by_subdomain(cls, subdomain: str) -> Self | None:
        if subdomain == "":
            raise ValueError("subdomain is required")
        return await cls.objects.filter(subdomain=subdomain).get_or_none()

    @classmethod
    async def router_overrides(cls, company_id: str) -> dict[str, JsonObject]:
        """Only network rules, never the companies' other metadata or provider credentials."""
        rows = await execute_raw(
            """SELECT company_id, (metadata -> $3::text -> 'egress')::text AS routes
               FROM companies WHERE company_id IN ($1, $2)""",
            [company_id, SYSTEM_COMPANY_ID, AI_PROVIDERS_METADATA_KEY], using="shared",
        )
        result: dict[str, JsonObject] = {}
        for raw in rows:
            row = require_json_object(raw)
            owner, routes = row["company_id"], row["routes"]
            if routes is not None:
                if not isinstance(owner, str) or not isinstance(routes, str):
                    raise ValueError("Invalid Router policy")
                result[owner] = parse_json_object(routes)
        return result

    async def replace_ai_providers(self, updated: JsonObject) -> None:
        """Write only the AI profile. Reject stale edits and preserve concurrent billing and metadata."""
        async with atomic(using="shared"):
            current = await Company.objects.filter(company_id=self.company_id).for_update().get()
            if current.metadata.get(AI_PROVIDERS_METADATA_KEY) != self.metadata.get(AI_PROVIDERS_METADATA_KEY):
                raise ValueError("Company AI settings changed. Reload before saving.")
            metadata = dict(current.metadata)
            if updated:
                metadata[AI_PROVIDERS_METADATA_KEY] = updated
            else:
                _ = metadata.pop(AI_PROVIDERS_METADATA_KEY, None)
            current.metadata = metadata
            _ = await current.save(update_fields=["metadata"])
        self.metadata = metadata

    @classmethod
    async def put_member_roles(
        cls,
        company_id: str,
        user_id: str,
        roles: Sequence[str],
    ) -> Self:
        if not company_id.strip():
            raise ValueError("company_id is required")
        if not user_id.strip():
            raise ValueError("user_id is required")
        normalized = [role.strip() for role in roles if role.strip()]
        if not normalized:
            raise ValueError("company membership roles must be non-empty")
        async with atomic(using="shared"):
            company = await cls.objects.filter(company_id=company_id).for_update().get()
            members = dict(company.members)
            members[user_id] = list(normalized)
            company.members = members
            _ = await company.save(update_fields=["members"])
            return company

    @classmethod
    async def lock_by_id(cls, company_id: str, *, shared: bool = False) -> Self:
        """Блокировка компании для операций с балансом, выдачи и отзыва ключей внутри shared-транзакции."""
        query = cls.objects.filter(company_id=company_id)
        company = await (query.for_share() if shared else query.for_update()).get_or_none()
        if company is None:
            raise ValueError(f"Company {company_id} not found")
        return company

    @classmethod
    async def add_balance(
        cls, company_id: str, amount: Decimal | float, *, kind: str, reference: str, actor_id: str,
    ) -> Self:
        async with atomic(using="shared"):
            company = await cls.lock_by_id(company_id)
            await company.post_locked_balance_delta(amount, kind=kind, reference=reference, actor_id=actor_id)
            return company

    async def post_locked_balance_delta(
        self, amount: Decimal | float, *, kind: str, reference: str, actor_id: str,
        rollover_period: datetime | None = None,
    ) -> None:
        entry = await BalanceEntry.post(
            company_id=self.company_id, position=self.balance_version, kind=kind, reference=reference,
            actor_id=actor_id, amount=Decimal(str(amount)), balance=self.balance, spent=self.current_month_spent,
            period=self.billing_period_start, rollover_period=rollover_period,
        )
        self.balance = entry.balance_after
        self.current_month_spent = entry.spent_after
        self.billing_period_start = entry.period_start
        self.balance_version = entry.position

    @classmethod
    async def start_billing_period(cls, company_id: str) -> bool:
        async with atomic(using="shared"):
            company = await cls.lock_by_id(company_id)
            start = utcnow().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
            if company.billing_period_start >= start:
                return False
            await company.post_locked_balance_delta(
                Decimal(0), kind="period", reference=start.strftime("%Y-%m"), actor_id="scheduler", rollover_period=start,
            )
            return True

    @classmethod
    async def discard_member(cls, company_id: str, user_id: str) -> Self:
        if not company_id.strip():
            raise ValueError("company_id is required")
        if not user_id.strip():
            raise ValueError("user_id is required")
        async with atomic(using="shared"):
            company = await cls.objects.filter(company_id=company_id).for_update().get()
            if user_id not in company.members:
                raise ValueError(f"company member not found: {user_id}")
            members = dict(company.members)
            del members[user_id]
            company.members = members
            _ = await company.save(update_fields=["members"])
            return company
