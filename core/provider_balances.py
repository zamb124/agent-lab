"""Read-only account snapshots. Platform and BYOK use distinct namespaces and grants."""

import asyncio
import hashlib
import json
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal
from operator import is_none
from typing import Literal

import httpx2
from pydantic import Field

from core.ai.providers import OPENAI_COMPATIBLE_LLM_PROVIDER_ORDER, provider_display_name
from core.authz.service import AuthzService
from core.clients.redis_client import RedisClient
from core.events import publish_event_to_company, register_platform_event
from core.logging import get_logger
from core.models import StrictBaseModel
from core.models.identity_models import SYSTEM_COMPANY_ID, Company
from core.models.identity_models.contracts import AI_PROVIDERS_METADATA_KEY
from core.search.providers import COMPANY_SEARCH_METADATA_KEY, SEARCH_ACCOUNTS
from core.tasks import TaskSpec, enqueue
from core.utils.time import Instant, utcnow

logger = get_logger(__name__)

type ProviderBalanceGroup = Literal["ai", "search"]
type ProviderBalanceStatus = Literal[
    "ok", "pending", "unsupported", "not_configured", "billing_required",
    "denied", "rate_limited", "unavailable", "stale",
]
_ACCOUNTS: dict[ProviderBalanceGroup, dict[str, str]] = {
    "ai": {name: provider_display_name(name) for name in OPENAI_COMPATIBLE_LLM_PROVIDER_ORDER},
    "search": {name: label for name, label in SEARCH_ACCOUNTS.items()},
}
_MAX_AGE = timedelta(minutes=30)
_RETENTION = timedelta(days=1)


class ProviderBalanceUpdate(StrictBaseModel):
    group: ProviderBalanceGroup


BALANCES_UPDATED = "frontend/provider_balances/updated"
register_platform_event(
    BALANCES_UPDATED, ProviderBalanceUpdate, description="Обновлены остатки на счетах провайдеров платформы",
)


class BalanceAmount(StrictBaseModel):
    amount: str = Field(pattern=r"^-?\d{1,18}(\.\d{1,18})?$")
    period_budget: bool = False
    estimated: bool = False
    unit: str = Field(pattern=r"^([A-Z]{3}|credits|plan_credits|caps)$")


class ProviderBalance(StrictBaseModel):
    provider: str
    label: str
    capability: str | None = None
    connection_ref: str | None = Field(default=None, exclude_if=is_none)
    group: ProviderBalanceGroup
    status: ProviderBalanceStatus
    checked_at: Instant | None
    measured_at: Instant | None
    balance: BalanceAmount | None


class ProviderBalances(StrictBaseModel):
    items: list[ProviderBalance]
    checking: bool = False


class _Observation(StrictBaseModel):
    revision: str
    row: ProviderBalance


class _Batch(StrictBaseModel):
    observations: dict[str, _Observation]
    collected_at: Instant


def decimal_amount(value: str | float) -> Decimal:
    """Reject missing fields, booleans, non-finite numbers and unreasonable scales."""
    if isinstance(value, str) and len(value) > 64:
        raise ValueError("Invalid balance")
    amount = Decimal(str(value))
    if not amount.is_finite() or abs(amount.adjusted()) > 18:
        raise ValueError("Invalid balance")
    return Decimal(0) if amount.is_zero() else amount


@dataclass(frozen=True)
class BalanceSource:
    revision: str
    read: Callable[[], Awaitable[httpx2.Response]] = field(repr=False)
    parse: Callable[[bytes], BalanceAmount]


type InactiveSource = Literal["not_configured", "unsupported", "billing_required"]


@dataclass(frozen=True)
class BlockedBalanceSource:
    revision: str
    status: Literal["denied", "unavailable"]


type Source = BalanceSource | BlockedBalanceSource | InactiveSource


@dataclass(frozen=True)
class BalanceAccount:
    provider: str
    label: str
    source: Source
    capability: str | None = None
    connection_ref: str | None = None


def _company_key(company: Company, group: ProviderBalanceGroup) -> str | None:
    if company.company_id == SYSTEM_COMPANY_ID or company.status != "active":
        raise ValueError("Expected active BYOK company")
    config = company.metadata.get(AI_PROVIDERS_METADATA_KEY if group == "ai" else COMPANY_SEARCH_METADATA_KEY)
    if not config:
        return None
    # Replacing or removing even one encrypted key makes every older snapshot unreachable.
    revision = hashlib.sha256(json.dumps([company.company_id, config], sort_keys=True).encode()).hexdigest()
    return f"company:provider_balances:{group}:{revision}"


async def balance_company(authz: AuthzService, company_id: str, user_id: str) -> Company | None:
    if company_id == SYSTEM_COMPANY_ID or not await authz.check_company_admin(company_id=company_id, user_id=user_id):
        return None
    company = await Company.get(company_id)
    return company if company and company.status == "active" else None


async def _observe(
    row: ProviderBalance, source: BalanceSource | BlockedBalanceSource, previous: _Observation | None,
) -> _Observation:
    if isinstance(source, BlockedBalanceSource):
        row.status = source.status
    else:
        await _read_balance(row, source)
    row.checked_at = utcnow()
    if (row.status != "ok" and previous and previous.revision == source.revision
            and previous.row.measured_at and row.checked_at - previous.row.measured_at < _RETENTION):
        row.measured_at = previous.row.measured_at
        row.balance = previous.row.balance
    return _Observation(revision=source.revision, row=row)


async def _read_balance(row: ProviderBalance, source: BalanceSource) -> None:
    try:
        async with asyncio.timeout(100):
            response = await source.read()
        if response.status_code == 200:
            row.balance = source.parse(response.content)
            row.measured_at = utcnow()
            row.status = "ok"
        elif response.status_code in (401, 403):
            row.status = "denied"
        elif response.status_code == 429:
            row.status = "rate_limited"
        else:
            row.status = "unavailable"
    except (httpx2.HTTPError, OSError, ValueError, ArithmeticError) as exc:
        logger.warning("provider_balance.read_failed", provider=row.provider, reason=type(exc).__name__)
        row.status = "unavailable"


class ProviderBalanceStore:
    """A single atomic snapshot per owning worker. Never return connection revisions."""

    def __init__(self, redis_client: RedisClient) -> None:
        self._redis: RedisClient = redis_client

    @staticmethod
    def _row(group: ProviderBalanceGroup, provider: str, status: ProviderBalanceStatus) -> ProviderBalance:
        return ProviderBalance(
            provider=provider, group=group, label=_ACCOUNTS[group][provider], status=status,
            balance=None, measured_at=None, checked_at=None,
        )

    async def scheduled_refresh(
        self, group: ProviderBalanceGroup, sources: Mapping[str, Source], company_id: str, schedule_task_id: str,
    ) -> int:
        if company_id != SYSTEM_COMPANY_ID or not schedule_task_id:
            raise ValueError("Expected system schedule")
        count = await self.refresh(group, sources)
        if count is None:
            return 0
        # Company events carry no financial data. The read operation rechecks FGA membership.
        await publish_event_to_company(SYSTEM_COMPANY_ID, BALANCES_UPDATED, {"group": group})
        return count

    async def refresh(self, group: ProviderBalanceGroup, sources: Mapping[str, Source]) -> int | None:
        if sources.keys() != _ACCOUNTS[group].keys():
            raise ValueError("Incomplete provider inventory")
        accounts = {name: BalanceAccount(name, _ACCOUNTS[group][name], source) for name, source in sources.items()}
        return await self._collect(f"platform:provider_balances:{group}", group, accounts)

    async def refresh_company(
        self, company: Company, group: ProviderBalanceGroup, accounts: Mapping[str, BalanceAccount],
    ) -> int:
        key = _company_key(company, group)
        if key is None:
            return 0
        count = await self._collect(key, group, accounts)
        if count is not None:
            await publish_event_to_company(company.company_id, BALANCES_UPDATED, {"group": group})
        return count or 0

    async def _collect(
        self, key: str, group: ProviderBalanceGroup, accounts: Mapping[str, BalanceAccount],
    ) -> int | None:
        if not await self._redis.set_nx(f"{key}:collecting", "1", 120):
            return None
        raw = await self._redis.get(key)
        previous = _Batch.model_validate_json(raw).observations if raw else {}
        limit = asyncio.Semaphore(4)

        async def collect(name: str, account: BalanceAccount) -> _Observation:
            source = account.source
            row = ProviderBalance(
                provider=account.provider, label=account.label, group=group, capability=account.capability,
                connection_ref=account.connection_ref,
                status=source if isinstance(source, str) else "pending", balance=None, measured_at=None, checked_at=None,
            )
            if isinstance(source, str):
                return _Observation(revision="", row=row)
            async with limit:
                return await _observe(row, source, previous.get(name))

        results = await asyncio.gather(*(collect(name, account) for name, account in accounts.items()))
        batch = _Batch(observations=dict(zip(accounts, results, strict=True)), collected_at=utcnow())
        if not await self._redis.compare_and_set(key, raw, batch.model_dump_json(), ttl=int(_RETENTION.total_seconds())):
            raise RuntimeError("Concurrent balance publication")
        return sum(item.row.status == "ok" for item in batch.observations.values())

    async def company_snapshot(
        self, company: Company, user_id: str, tasks: Mapping[ProviderBalanceGroup, TaskSpec],
    ) -> ProviderBalances:
        snapshot = ProviderBalances(items=[])
        now = utcnow()
        for group, task in tasks.items():
            key = _company_key(company, group)
            if key is None:
                continue
            raw = await self._redis.get(key)
            batch = _Batch.model_validate_json(raw) if raw else None
            if batch:
                snapshot.items.extend(self._visible(item.row, now) for item in batch.observations.values())
            if batch is None or now - batch.collected_at >= timedelta(minutes=15):
                snapshot.checking = True
                if await self._redis.set_nx(f"{key}:queued", "1", 120):
                    _ = await enqueue(task, company_id=company.company_id, user_id=user_id)
        return snapshot

    @staticmethod
    def _visible(row: ProviderBalance, now: Instant) -> ProviderBalance:
        if row.checked_at and now - row.checked_at > _MAX_AGE:
            row.status = "stale"
        if row.measured_at and now - row.measured_at >= _RETENTION:
            row.balance = None
            row.measured_at = None
        return row

    async def snapshot(
        self, *, manual_ai: Mapping[str, InactiveSource] | None = None,
    ) -> ProviderBalances:
        rows: list[ProviderBalance] = []
        now = utcnow()
        for group, accounts in _ACCOUNTS.items():
            raw = await self._redis.get(f"platform:provider_balances:{group}")
            observations = _Batch.model_validate_json(raw).observations if raw else {}
            for provider in accounts:
                if group == "ai" and manual_ai is not None and provider in manual_ai:
                    rows.append(self._row(group, provider, manual_ai[provider]))
                    continue
                observation = observations.get(provider)
                if observation is None:
                    rows.append(self._row(group, provider, "pending"))
                    continue
                rows.append(self._visible(observation.row, now))
        return ProviderBalances(items=rows)
