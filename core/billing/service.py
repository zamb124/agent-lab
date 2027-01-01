"""
Сервис биллинга и учета использования ресурсов.
Работает на уровне компаний.
"""

from __future__ import annotations

import copy
import json
import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from decimal import Decimal
from math import isfinite
from typing import TypedDict

from linnex_native import effective_rate
from oxyde import atomic
from oxyde.exceptions import UniqueViolationError

import core.tracing.attributes as trace_attr
from core.ai.models.model_record import AIModelRecord
from core.ai.providers import PROVIDER_INFERENCE
from core.billing.cbr_rate_provider import require_usd_to_rub_rate
from core.billing.default_settlement_rules import (
    SANDBOX_COMPUTE_RULE,
    default_settlement_rules_document,
)
from core.billing.exceptions import BillingBalanceBlockedError
from core.billing.model_pricing import ModelTariff, TokenTariff, unit_total
from core.billing.router import (
    FreeQuotaExceeded,
    RouterActivityItem,
    RouterAdmission,
    RouterCacheWrite,
    RouterConflictError,
    RouterDailyBudget,
    RouterDecision,
    RouterImageUsage,
    RouterModelSelection,
    RouterProjectActivity,
    RouterProjectBudget,
    RouterProjectLimits,
    RouterProjectQuotaExceeded,
    RouterReceipt,
    RouterUnitPrice,
    RouterUsage,
    captured_charge,
    captured_tariff,
    settled_pricing,
    snapshot,
)
from core.billing.settlement_rules import (
    SettlementRule,
    SettlementRulesDocument,
    parse_settlement_rules_json,
    quantity_from_span,
    resolve_matched_rules_by_priority_asc,
)
from core.billing.span_billing_settlement import SpanBillingSettlement
from core.context import get_context
from core.errors.boundary import PlatformConflictError
from core.i18n import t
from core.identity.legal_access import check_workspace
from core.logging import get_logger
from core.models.billing_models import (
    BillingCostOrigin,
    TariffPlan,
    UsageRecord,
    UsageType,
)
from core.models.billing_resource_price import PLATFORM_PRICE_COMPANY_ID, BillingResourcePrice
from core.models.billing_settlement_rules import (
    PLATFORM_SETTLEMENT_RULES_ID,
    BillingSettlementRules,
)
from core.models.i18n_models import Language
from core.models.identity_models import SYSTEM_COMPANY_ID, Company, User
from core.models.router_operation import RouterOperation
from core.models.router_project_limit import RouterProjectLimit
from core.models.router_reconciliation import RouterReconciliation
from core.models.sandbox_month import COMPUTE_RESOURCE, PRICE_PER_SECOND
from core.pagination import encode_cursor
from core.tracing.models import Span
from core.types import JsonObject, model_json_object, require_json_object
from core.utils.time import utcnow
from core.websocket.publisher import Notification, NotificationType, notify_user

logger = get_logger(__name__)

BALANCE_BLOCK_OPERATION_LLM = "llm"
BALANCE_BLOCK_OPERATION_EMBEDDING = "embedding"
BALANCE_BLOCK_OPERATION_VISION = "vision"
BALANCE_BLOCK_OPERATION_IMAGE = "image"
BALANCE_BLOCK_OPERATION_SPEECH = "speech"
BALANCE_BLOCK_OPERATION_LIVEKIT_ROOM = "livekit_room"
BALANCE_BLOCK_OPERATION_LIVEKIT_EGRESS = "livekit_egress"
BALANCE_BLOCK_OPERATION_SEARCH = "search"
BALANCE_BLOCK_OPERATION_SANDBOX = "sandbox"

COST_ORIGIN_PLATFORM: BillingCostOrigin = "platform"
COST_ORIGIN_COMPANY: BillingCostOrigin = "company"

_BALANCE_BLOCK_OPERATION_I18N_KEYS: dict[str, str] = {
    BALANCE_BLOCK_OPERATION_LLM: "billing.notifications.blocked_operation.llm",
    BALANCE_BLOCK_OPERATION_EMBEDDING: "billing.notifications.blocked_operation.embedding",
    BALANCE_BLOCK_OPERATION_VISION: "billing.notifications.blocked_operation.vision",
    BALANCE_BLOCK_OPERATION_IMAGE: "billing.notifications.blocked_operation.image",
    BALANCE_BLOCK_OPERATION_SPEECH: "billing.notifications.blocked_operation.speech",
    BALANCE_BLOCK_OPERATION_LIVEKIT_ROOM: "billing.notifications.blocked_operation.livekit_room",
    BALANCE_BLOCK_OPERATION_LIVEKIT_EGRESS: "billing.notifications.blocked_operation.livekit_egress",
    BALANCE_BLOCK_OPERATION_SEARCH: "billing.notifications.blocked_operation.search",
    BALANCE_BLOCK_OPERATION_SANDBOX: "billing.notifications.blocked_operation.sandbox",
}

class UsageStatsBucket(TypedDict):
    cost: float
    calls: int


class UserUsageStatsBucket(UsageStatsBucket):
    user_name: str | None


class CompanyUsageStats(TypedDict):
    total_cost: float
    total_calls: int
    by_resource: dict[str, UsageStatsBucket]
    by_user: dict[str, UserUsageStatsBucket]


class BillingService:
    """Сервис биллинга и контроля лимитов"""

    def __init__(
        self,
        tariff_prices: dict[TariffPlan, dict[str, dict[str, float]]] | None = None,
        resource_base_prices: dict[str, dict[str, float]] | None = None,
        balance_enforcement_enabled: bool = True,
        balance_enforcement_exempt_company_ids: list[str] | None = None,
    ):
        if tariff_prices is None:
            raise ValueError(
                'tariff_prices is required: pass from settings.billing.tariff_prices'
            )
        self._tariff_prices: dict[TariffPlan, dict[str, dict[str, float]]] = tariff_prices

        if resource_base_prices is None:
            raise ValueError('resource_base_prices is required (pass from settings.billing.resource_base_prices)')
        self._resource_base_prices_static: dict[str, dict[str, float]] = copy.deepcopy(resource_base_prices)
        _ = self._resource_base_prices_static.pop("tool", None)

        self._balance_enforcement_enabled: bool = balance_enforcement_enabled
        exempt = (
            balance_enforcement_exempt_company_ids
            if balance_enforcement_exempt_company_ids is not None
            else [SYSTEM_COMPANY_ID]
        )
        self._balance_enforcement_exempt_company_ids: frozenset[str] = frozenset(exempt)

    def _enforces_balance(self, company_id: str) -> bool:
        """Exemption affects available funds only. Prices, limits and usage still apply."""
        return self._balance_enforcement_enabled and company_id not in self._balance_enforcement_exempt_company_ids

    async def require_balance_for_billable_operation(
        self,
        company_id: str,
        user_id: str,
        *,
        operation_code: str,
        notification_service: str = "frontend",
        cost_origin: str = COST_ORIGIN_PLATFORM,
    ) -> None:
        """
        Pre-flight перед операцией, которая создаёт span с pending_settlement.
        При блокировке по балансу отправляет notify_user с пояснением (язык из контекста или RU).

        ``cost_origin == "company"`` — вызов идёт через ключ компании, биллинга нет, проверка
        баланса пропускается.
        """
        if cost_origin == COST_ORIGIN_COMPANY:
            return
        cid = (company_id or "").strip()
        if not cid:
            raise ValueError('company_id is required for the balance check')
        uid = (user_id or "").strip()
        if not uid:
            raise ValueError('user_id is required for balance check and notification')
        if operation_code not in _BALANCE_BLOCK_OPERATION_I18N_KEYS:
            raise ValueError(
                f"Unknown billing operation_code: {operation_code!r}. " +
                f"Allowed: {sorted(_BALANCE_BLOCK_OPERATION_I18N_KEYS.keys())}"
            )
        svc = (notification_service or "").strip()
        if not svc:
            raise ValueError('notification_service cannot be empty')
        if not self._enforces_balance(cid):
            return
        company = await Company.get(cid)
        if company is None:
            raise ValueError(f"Company {cid} not found")
        available = await self.available_balance(company)
        if available <= 0:
            ctx = get_context()
            lang = ctx.language if ctx is not None else Language.RU
            op_key = _BALANCE_BLOCK_OPERATION_I18N_KEYS[operation_code]
            operation_label = t(op_key, language=lang)
            title = t("billing.notifications.balance_blocked_title", language=lang)
            balance_s = f"{available:.2f}"
            message = t(
                "billing.notifications.balance_blocked_message",
                language=lang,
                operation=operation_label,
                company_name=company.name,
                balance=balance_s,
            )
            await notify_user(
                uid,
                Notification(
                    type=NotificationType.SYSTEM,
                    title=title,
                    message=message,
                    service=svc,
                    priority="high",
                    action_url="/billing",
                    data={
                        "event": "billing/balance/blocked",
                        "company_id": cid,
                        "operation_code": operation_code,
                        "code": "billing_balance_blocked",
                    },
                ),
            )
            detail = t(
                "billing.notifications.balance_blocked_api_detail",
                language=lang,
                company_id=cid,
                balance=balance_s,
                operation=operation_label,
            )
            raise BillingBalanceBlockedError(detail)

    async def company_may_incur_billable_operation_charge(self, company_id: str) -> bool:
        """
        Тихая проверка: можно ли запускать платный platform-billed вызов.

        Учитывает ``balance_enforcement_enabled`` и exempt-список. Не отправляет notify_user.
        При отсутствии компании в хранилище возвращает ``False``.
        """
        cid = (company_id or "").strip()
        if not cid:
            raise ValueError('company_id is required for company_may_incur_billable_operation_charge')
        if not self._enforces_balance(cid):
            return True
        company = await Company.get(cid)
        if company is None:
            return False
        return await self.available_balance(company) > 0

    @staticmethod
    async def available_balance(company: Company) -> Decimal:
        return Decimal(str(company.balance)) - await RouterOperation.held_for_company(company.company_id)

    async def subscription_funds(self, company_id: str) -> tuple[Company, Decimal, Decimal]:
        """Consistent view of posted balance and outstanding Router holds across settlement."""
        async with atomic(using="shared"):
            company = await Company.lock_by_id(company_id)
            available = await self.available_balance(company)
            return company, available, Decimal(str(company.balance)) - available

    async def can_use_resource(
        self,
        _user: User,
        company: Company,
        resource_name: str,
        quantity: int = 1,
    ) -> tuple[bool, str]:
        """
        Проверяет может ли компания использовать ресурс
        Возвращает (можно_ли, причина_если_нельзя)
        """
        if quantity < 1:
            return False, "quantity должна быть >= 1"

        # ВАЖНО: загружаем актуальную компанию из БД для проверки реального баланса
        actual_company = await Company.get(company.company_id)
        if not actual_company:
            return False, f"Компания {company.company_id} не найдена"

        unit_cost = await self._unit_cost_for_company(actual_company, resource_name)
        resource_cost = unit_total(unit_cost, quantity)

        # 2. Проверяем баланс компании (если ресурс платный)
        if resource_cost > 0:
            held = await RouterOperation.held_for_company(actual_company.company_id)
            if self._enforces_balance(actual_company.company_id):
                available = Decimal(str(actual_company.balance)) - held
                if available <= 0:
                    return False, f"На балансе компании недостаточно средств (доступно {available:.2f}₽). Пополните баланс."
                if available < resource_cost:
                    return False, f"Недостаточно средств на балансе, доступно {available:.2f}₽, требуется {resource_cost:.2f}₽"

            # 3. Проверяем месячный лимит расходов (если установлен)
            projected = Decimal(str(actual_company.current_month_spent)) + held + resource_cost
            if actual_company.monthly_budget > 0 and projected > Decimal(str(actual_company.monthly_budget)):
                return False, f"Превышен месячный лимит расходов: {projected:.2f}₽/{actual_company.monthly_budget}₽"

        return True, ""

    def managed_usd_multiplier(self, plan: TariffPlan) -> float:
        factors = self._tariff_prices.get(plan, {}).get("billing", {})
        multiplier = factors.get("rub", factors.get("*"))
        if multiplier is None:
            raise ValueError(f"Missing USD pricing multiplier for {plan.value}")
        if not isfinite(multiplier) or multiplier < 0:
            raise ValueError(f"Invalid USD pricing multiplier for {plan.value}")
        return multiplier

    async def capture_model_tariff(self, plan: TariffPlan, *, max_age: timedelta) -> ModelTariff:
        multiplier = self.managed_usd_multiplier(plan)
        rate = await require_usd_to_rub_rate(max_age=max_age)
        return ModelTariff.capture(plan, multiplier, rate)

    @staticmethod
    async def router_key_budgets(
        company_id: str, limits: dict[str, Decimal | None], *, at: datetime,
    ) -> dict[str, RouterDailyBudget]:
        midnight, reset = RouterDailyBudget.window(at)
        totals = await RouterOperation.daily_totals(company_id, "principal_id", list(limits), midnight, reset)
        budgets: dict[str, RouterDailyBudget] = {}
        for key, limit in limits.items():
            charged, held, _ = totals.get(key, (Decimal(0), Decimal(0), 0))
            budgets[key] = RouterDailyBudget.from_totals(limit, reset, charged, held)
        return budgets

    @staticmethod
    async def router_project_activity(
        company_id: str, project_id: str, *, key_id: str | None = None,
        operation_id: uuid.UUID | None = None, before: tuple[datetime, str] | None = None,
    ) -> RouterProjectActivity:
        """Recent requests use recorded charges, including zero. Missing evidence stays unknown."""
        items: list[RouterActivityItem] = []
        page_size = 20
        window = await RouterOperation.project_by_created_at_desc(
            company_id, project_id, limit=page_size + 1, key_id=key_id, operation_id=operation_id, before=before,
        )
        operations = window[:page_size]
        has_more = len(window) > page_size
        # Reconciliation preserves the original (possibly lost) receipt. Match the
        # counters to the evidence actually used for the final charge in one batch.
        decisions = await RouterReconciliation.get_many([
            op.operation_id for op in operations if op.state == "settled"
        ])
        for operation in operations:
            if operation.state not in ("admitted", "settled", "rejected", "reconciliation"):
                raise ValueError("Invalid Router operation state")
            decision = decisions.get(operation.operation_id)
            if decision is not None:
                attestation = RouterDecision.model_validate(decision.decision, context="stored")
                if decision.company_id != company_id:
                    raise ValueError("Router decision does not match operation")
                receipt = attestation.receipt
            else:
                receipt = RouterReceipt.model_validate(operation.receipt, context="stored") if operation.receipt else None
            if receipt and str(receipt.operation_id) != operation.operation_id:
                raise ValueError("Router receipt does not match operation")
            usage = receipt.usage if receipt and isinstance(receipt.usage, RouterUsage) else None
            details = usage.prompt_tokens_details if usage else None
            if operation.cost_origin not in (COST_ORIGIN_COMPANY, COST_ORIGIN_PLATFORM):
                raise ValueError("Invalid Router payer")
            items.append(RouterActivityItem(
                operation_id=operation.operation_id, created_at=operation.created_at,
                model_id=operation.model_id, endpoint=operation.endpoint,
                model_selection=RouterModelSelection.model_validate(operation.model_selection)
                if operation.model_selection is not None else None,
                billing_mode="byok" if operation.cost_origin == COST_ORIGIN_COMPANY else "managed",
                state=operation.state, charged_rub=operation.charged_rub, held_rub=operation.held_rub,
                prompt_tokens=usage.prompt_tokens if usage else None,
                completion_tokens=usage.completion_tokens if usage else None,
                reasoning_tokens=usage.completion_tokens_details.reasoning_tokens if usage and usage.completion_tokens_details else None,
                search_units=usage.search_units if usage else None,
                inference_units=receipt.inference_units if receipt and operation.state == "settled" else None,
                reconciled=decision is not None,
                cached_tokens=details.cached_tokens if details else None,
                cache_write_tokens=details.cache_write_tokens if details else None,
                cache_writes=RouterCacheWrite.breakdown(details),
                uncached_tokens=usage.uncached_tokens if usage else None,
                pricing=settled_pricing(
                    operation.tariff, receipt.usage, operation.charged_rub, inference_units=receipt.inference_units,
                ) if operation.state == "settled" and operation.cost_origin == COST_ORIGIN_PLATFORM and receipt else None,
                request_id=operation.parent_id or operation.operation_id,
                proxy_replaced=bool(operation.receipt and operation.receipt.get("proxy_attempt") == "replacement"),
            ))
        return RouterProjectActivity(
            project_id=project_id, key_id=key_id, items=items, has_more=has_more,
            next_cursor=encode_cursor(operations[-1].created_at, operations[-1].operation_id) if has_more else None,
        )

    @staticmethod
    async def router_project_budgets(
        company_id: str, projects: list[str], *, at: datetime,
    ) -> dict[str, RouterProjectBudget]:
        """Read all requested projects in two queries, including usage before the first limit."""
        ids = list(dict.fromkeys(projects))
        policies = await RouterProjectLimit.for_projects(company_id, ids)
        return await BillingService._project_budgets(company_id, ids, policies, at)

    @staticmethod
    async def _project_budgets(
        company_id: str, ids: list[str], policies: dict[str, RouterProjectLimit], at: datetime,
    ) -> dict[str, RouterProjectBudget]:
        midnight, reset = RouterDailyBudget.window(at)
        totals = await RouterOperation.daily_totals(company_id, "project_id", ids, midnight, reset)
        budgets: dict[str, RouterProjectBudget] = {}
        for project in ids:
            row = policies.get(project)
            limit = row.managed_daily_limit_rub if row else None
            quota = row.byok_daily_requests if row else None
            charged, held, count = totals.get(project, (Decimal(0), Decimal(0), 0))
            budgets[project] = RouterProjectBudget(
                project_id=project, revision=row.revision if row else 0,
                updated_by=row.updated_by if row else None, updated_at=row.updated_at if row else None,
                managed_daily_limit_rub=limit, byok_daily_requests=quota,
                managed=RouterDailyBudget.from_totals(limit, reset, charged, held),
                byok_admissions=count, byok_remaining=None if quota is None else max(0, quota - count),
            )
        return budgets

    async def update_router_project_limits(
        self, company_id: str, actor: str, change: RouterProjectLimits,
    ) -> RouterProjectBudget:
        async with atomic(using="shared"):
            _ = await Company.lock_by_id(company_id)
            if not await RouterProjectLimit.replace_locked(
                company_id, change.project_id, actor, change.revision,
                change.managed_daily_limit_rub, change.byok_daily_requests,
            ):
                raise PlatformConflictError("Router project limits changed. Reload before editing.", error_code="router_limits_changed")
            budgets = await self.router_project_budgets(company_id, [change.project_id], at=utcnow())
            return budgets[change.project_id]

    async def _check_router_project_limit(
        self, operation: RouterOperation, policy: RouterProjectLimit | None,
    ) -> None:
        origin = operation.cost_origin
        if origin not in ("company", "platform"):
            raise ValueError("Invalid Router cost origin")
        if policy is None:
            return
        if (policy.company_id, policy.project_id) != (operation.company_id, operation.project_id):
            raise ValueError("Router project policy mismatch")
        if (policy.byok_daily_requests if origin == "company" else policy.managed_daily_limit_rub) is None:
            return
        budgets = await self._project_budgets(
            operation.company_id, [policy.project_id], {policy.project_id: policy}, operation.created_at,
        )
        project = budgets[policy.project_id]
        check = project.check(origin, operation.held_rub)
        if check == "project_byok_quota_exceeded":
            raise RouterProjectQuotaExceeded
        if check == "project_daily_limit_exceeded":
            raise BillingBalanceBlockedError(check)

    async def admit_router_operation[T](
        self, company_id: str, authorize: Callable[[Company], tuple[RouterAdmission, T]], *,
        max_age: timedelta, network_path: JsonObject | None = None, replacing: JsonObject | None = None,
        lock_principal: Callable[[], Awaitable[None]] | None = None,
        before_commit: Callable[[RouterOperation, T], Awaitable[None]] | None = None,
    ) -> tuple[RouterOperation, T]:
        """Resolve, reserve and bind one grant under the same principal and account locks."""
        async with RouterOperation.lock_admission(company_id, lock_principal) as company:
            request, route = authorize(company)
            _ = await check_workspace(company, request.user_id)
            operation = await self._reserve_router_operation(
                company, request, max_age=max_age, network_path=network_path, replacing=replacing,
            )
            if before_commit is not None:
                await before_commit(operation, route)
            return operation, route

    async def _reserve_router_operation(
        self, company: Company, request: RouterAdmission, *,
        max_age: timedelta, network_path: JsonObject | None, replacing: JsonObject | None,
    ) -> RouterOperation:
        selection = request.model_selection.model_dump(mode="json") if request.model_selection else None
        if request.company_id != company.company_id:
            raise ValueError("Router admission company mismatch")
        scope = request.scope_digest()
        held = None
        project_limit = None
        if replacing is not None:
            prior = await RouterOperation.for_settlement(company.company_id, str(request.operation_id))
            if prior is None or not network_path:
                raise ValueError("Missing original Router admission")
        elif request.free_pool or request.free_local_retrieval:
            prior = await RouterOperation.by_scope_digest(company.company_id, scope)
        else:
            held, prior, project_limit = await RouterOperation.admission_snapshot(
                company.company_id, scope, project_id=request.project_id, managed=request.cost_origin == COST_ORIGIN_PLATFORM,
            )
        if prior is not None:
            changed = (
                prior.scope_digest != scope
                or prior.selection_digest != request.selection_digest
                or prior.model_selection != selection
                or prior.request_digest != request.request_digest
                or prior.user_id != request.user_id
                or prior.cost_origin != request.cost_origin
                or prior.connection_revision != request.connection_revision
                or prior.model_id != request.model_id
                or prior.endpoint != request.endpoint
            )
            if (not changed and replacing is not None and network_path and prior.network_path == replacing
                    and prior.allows_reconnect()):
                await prior.replace_network_path(network_path)
                return prior
            raise RouterConflictError(prior.operation_id, changed=changed)
        if bool(request.model_attempt) != bool(request.parent_id) or (request.parent_id and not request.previous_scope):
            raise ValueError("Incomplete Router model attempt")
        previous = None
        if request.previous_scope is not None:
            previous = await RouterOperation.by_scope_digest(company.company_id, request.previous_scope)
            if (previous is None or previous.state != "rejected" or previous.user_id != request.user_id
                    or previous.cost_origin != request.cost_origin):
                raise ValueError("Router requires a confirmed rejection before the next candidate")
            if previous.selection_digest != request.selection_digest or (
                request.free_pool != (previous.tariff is not None and previous.tariff.get("source") == "platform_free")
            ):
                raise RouterConflictError(previous.operation_id, changed=True)
            if request.parent_id is not None and (
                request.selection_digest is None or previous.model_attempt != request.model_attempt - 1
                or (previous.parent_id or previous.operation_id) != str(request.parent_id)
                or previous.request_digest != request.request_digest or previous.endpoint != request.endpoint
                or previous.principal_id != request.principal_id or previous.project_id != request.project_id
                or previous.model_id == request.model_id
            ):
                raise ValueError("Invalid Router model attempt")
        operation = RouterOperation(
            parent_id=str(request.parent_id) if request.parent_id else None,
            selection_digest=request.selection_digest,
            model_selection=selection,
            model_attempt=request.model_attempt if request.selection_digest else None,
            operation_id=str(request.operation_id), company_id=company.company_id,
            user_id=request.user_id, project_id=request.project_id, principal_id=request.principal_id,
            endpoint=request.endpoint, model_id=request.model_id, connection_revision=request.connection_revision,
            request_digest=request.request_digest, scope_digest=scope, cost_origin=request.cost_origin,
            network_path=network_path,
        )
        if request.free_provider is not None:
            observed_at, wait = await RouterOperation.free_window(
                request.free_provider, request.free_quota, project=(company.company_id, request.project_id),
            )
            if wait:
                raise FreeQuotaExceeded(wait)
            operation.created_at = operation.updated_at = observed_at
            # Platform credentials with an explicit zero price. No FX or credit prerequisite.
            operation.tariff = {"source": "platform_free", "provider": request.free_provider}
            operation.reservation_id = str(uuid.uuid4())
        elif request.cost_origin == COST_ORIGIN_PLATFORM:
            # A new hold checks live funds against the original price. A
            # rejection never authorizes a different currency or tariff.
            tariff = None
            frozen = None
            if previous is not None:
                if not previous.tariff:
                    raise RouterConflictError(previous.operation_id, changed=True)
                frozen = captured_tariff(previous.tariff)
                if isinstance(frozen, ModelTariff) != (request.maximum_usd is not None):
                    raise RouterConflictError(previous.operation_id, changed=True)
            if request.inference_units is not None:
                if previous is not None or replacing is not None:
                    raise ValueError("Inference cannot replace an existing attempt")
                resource, unit = await self._inference_price(company, request)
                maximum = unit_total(unit, request.inference_units)
                operation.tariff = {
                    "source": PROVIDER_INFERENCE, "resource": resource, "unit_rub": str(unit),
                    "units": request.inference_units,
                }
            elif request.maximum_usd is not None:
                tariff = frozen if isinstance(frozen, ModelTariff) else await self.capture_model_tariff(
                    company.tariff_plan, max_age=max_age,
                )
                maximum = tariff.charge(request.maximum_usd)
                operation.tariff = snapshot(tariff)
            elif request.maximum_token_rub is not None and request.endpoint in {
                "chat/completions", "messages", "responses", "generateContent", "streamGenerateContent"
            }:
                maximum = request.maximum_token_rub
            else:
                raise ValueError("Missing applicable Managed tariff")
            if not request.free_local_retrieval:
                if held is None:
                    raise ValueError("Missing Managed admission snapshot")
                if self._enforces_balance(company.company_id) and maximum + held > Decimal(str(company.balance)):
                    raise BillingBalanceBlockedError("insufficient_balance")
                spent = Decimal(str(company.current_month_spent))
                if company.monthly_budget > 0 and spent + held + maximum > Decimal(str(company.monthly_budget)):
                    raise BillingBalanceBlockedError("company_budget_exceeded")
                operation.held_rub = maximum
                await self._check_router_project_limit(operation, project_limit)
                if request.daily_limit_rub is not None:
                    budgets = await self.router_key_budgets(
                        company.company_id, {request.principal_id: request.daily_limit_rub}, at=operation.created_at,
                    )
                    remaining = budgets[request.principal_id].remaining_rub
                    if remaining is None or maximum > remaining:
                        raise BillingBalanceBlockedError("key_daily_limit_exceeded")
                if request.maximum_token_rub is not None:
                    operation.tariff = snapshot(frozen if frozen is not None else await self._token_tariff(company))
            operation.reservation_id = str(uuid.uuid4())
        else:
            await self._check_router_project_limit(operation, project_limit)
            if request.inference_units is not None:
                operation.tariff = {
                    "source": PROVIDER_INFERENCE, "resource": f"{request.unit_provider}:byok",
                    "units": request.inference_units, "unit_rub": "0",
                }
        await operation.insert_admission()
        return operation

    async def settle_router_operation(
        self, company_id: str, receipt: RouterReceipt, *, expected_path: JsonObject | None = None,
        wire_digest: str | None = None,
    ) -> tuple[RouterOperation, bool]:
        """Commit the receipt, release and usage together, preserving an unknown outcome for reconciliation."""
        evidence = model_json_object(receipt, exclude_none=True)
        operation_id = str(receipt.operation_id)
        async with atomic(using="shared"):
            company = await Company.lock_by_id(company_id)
            operation = await RouterOperation.for_settlement(company_id, operation_id)
            if operation is None:
                raise ValueError("Router operation not found")
            if operation.network_path != expected_path:
                raise RouterConflictError(operation_id, changed=True)
            if operation.receipt is not None:
                if RouterReceipt.model_validate(operation.receipt, context="stored") != receipt:
                    raise RouterConflictError(operation_id, changed=True)
                return operation, False
            # A timeout only flags a missing receipt. A late first receipt still
            # competes with independent evidence under the same two row locks.
            if operation.state != "admitted" and not (
                operation.state == "reconciliation" and operation.review_stage > 0
            ):
                raise RouterConflictError(operation_id, changed=True)
            if operation.pending_receipt is not None and RouterReceipt.from_wire(
                operation.pending_receipt.encode(),
            ) != receipt:
                raise RouterConflictError(operation_id, changed=True)
            operation.receipt = evidence
            operation.receipt_wire_digest = wire_digest
            await self._apply_router_outcome(company, operation, receipt)
            await operation.save_outcome()
            return operation, True

    async def flag_overdue_router_operations(self, *, company_id: str | None = None) -> dict[str, int]:
        """Signal a durable review once per stage. Never infer usage, release a hold or replay a request."""
        alerts = await RouterOperation.flag_overdue(company_id)
        escalated = 0
        for alert in alerts:
            if alert["reason"] == "open_stream":
                logger.info("router.long_running_stream", **alert)
            elif alert["review_stage"] == 2:
                escalated += 1
                logger.error("router.review_escalated", **alert)
            else:
                logger.warning("router.review_due", **alert)
        return {"flagged": len(alerts), "escalated": escalated}

    async def reconcile_router_operation(self, company_id: str, decision: RouterDecision) -> RouterOperation:
        """Reconcile a lost or uncertain receipt only with verified, independently sourced evidence."""
        receipt = decision.receipt
        operation_id = str(receipt.operation_id)
        data = model_json_object(decision, exclude_none=True)
        async with atomic(using="shared"):
            company = await Company.lock_by_id(company_id)
            operation = await RouterOperation.for_settlement(company_id, operation_id)
            if operation is None:
                raise ValueError("Router operation not found")
            previous = await RouterReconciliation.get(operation_id)
            if previous is not None and RouterDecision.model_validate(previous.decision, context="stored") == decision:
                return operation
            if (
                previous is not None or operation.state not in {"admitted", "reconciliation"}
                or operation.connection_revision != decision.connection_revision
                or operation.request_digest != decision.request_digest
            ):
                raise RouterConflictError(operation_id, changed=True)
            record = RouterReconciliation(
                operation_id=operation_id, company_id=company_id, evidence_digest=decision.evidence_digest,
                authority_id=decision.authority_id, decision=data,
            )
            try:
                await record.insert_decision()
            except UniqueViolationError as exc:
                raise RouterConflictError(operation_id, changed=True) from exc
            await self._apply_router_outcome(company, operation, receipt, decision=record)
            if operation.state == "reconciliation":
                raise ValueError("Evidence cannot settle this Router operation within the approved tariff and reserve")
            await operation.save_outcome()
            return operation

    async def _apply_router_outcome(
        self, company: Company, operation: RouterOperation, receipt: RouterReceipt,
        *, decision: RouterReconciliation | None = None,
    ) -> None:
        operation.state = "reconciliation"
        if receipt.outcome == "rejected":
            operation.state = "rejected"
            operation.held_rub = Decimal(0)
            return
        if receipt.outcome != "completed":
            return
        if operation.tariff and operation.tariff.get("source") == PROVIDER_INFERENCE:
            price = RouterUnitPrice.from_snapshot(operation.tariff, receipt.inference_units)
            if price is None or price.total != operation.held_rub:
                return
            if operation.cost_origin == COST_ORIGIN_COMPANY:
                if price.total == 0:
                    await self._settle_router_charge(company, operation, Decimal(0), COST_ORIGIN_COMPANY, decision)
                return
            if price.unit_rub == 0:
                await self._settle_router_charge(company, operation, Decimal(0), COST_ORIGIN_PLATFORM, decision)
                return
            await self._confirm_router_charge(company, operation, price.total, decision)
            return
        if receipt.usage is None:
            return
        if isinstance(receipt.usage, RouterImageUsage) and operation.endpoint not in ("images/generations", "images/edits"):
            return
        if operation.cost_origin == COST_ORIGIN_COMPANY:
            await self._settle_router_charge(company, operation, Decimal(0), COST_ORIGIN_COMPANY, decision)
        elif operation.cost_origin == COST_ORIGIN_PLATFORM and operation.tariff is not None:
            if operation.tariff.get("source") == "platform_free":
                # Preserve actual provider evidence even when the platform owes
                # no customer charge. Unknown spend must never be reported as zero.
                provider = operation.tariff.get("provider")
                cost = receipt.usage.cost
                # A private replica has no upstream invoice. Keep requiring the
                # actual token receipt and preserve any unexpected positive cost.
                if provider == PROVIDER_INFERENCE and cost is None:
                    cost = Decimal(0)
                if cost is None or not isinstance(provider, str):
                    return
                if cost > 0:
                    await AIModelRecord.quarantine_charged_model(provider, operation.model_id)
                    logger.error(
                        "router.free_unexpected_charge", provider=provider, operation_id=operation.operation_id,
                        model=operation.model_id, cost_usd=cost,
                    )
                    return
                await self._settle_router_charge(company, operation, Decimal(0), COST_ORIGIN_PLATFORM, decision)
                return
            charge = captured_charge(operation.tariff, receipt.usage)
            if charge is None or charge > operation.held_rub:
                return
            await self._confirm_router_charge(company, operation, charge, decision)

    async def _confirm_router_charge(
        self, company: Company, operation: RouterOperation, charge: Decimal, decision: RouterReconciliation | None,
    ) -> None:
        within_budget = company.monthly_budget <= 0 or (
            Decimal(str(company.current_month_spent)) + charge <= Decimal(str(company.monthly_budget))
        )
        if within_budget and (not self._enforces_balance(company.company_id) or await self.available_balance(company) >= 0):
            await self._settle_router_charge(company, operation, charge, COST_ORIGIN_PLATFORM, decision)

    async def _inference_price(self, company: Company, request: RouterAdmission) -> tuple[str, Decimal]:
        resource = {
            "embeddings": "embedding:*", "rerank": f"rerank:{request.model_id}",
            "audio/speech": f"tts:{request.unit_provider}", "audio/transcriptions": f"stt:{request.unit_provider}",
            "audio/vad": "vad:inference", "audio/vad/stream": "vad:inference",
        }.get(request.endpoint)
        if not resource or request.model_id == "byok":
            raise ValueError("Unsupported local resource")
        if request.free_local_retrieval:
            return resource, Decimal(0)
        category, name = resource.split(":", 1)
        catalog = await self.get_effective_resource_base_prices_for_company(company.company_id)
        unit = self.catalog_unit(catalog, company.tariff_plan, category, name)
        if unit is None:
            raise ValueError("Missing inference price")
        if not unit.is_finite() or unit < 0:
            raise ValueError("Invalid inference price")
        return resource, unit

    async def _settle_router_charge(
        self, company: Company, operation: RouterOperation, charge: Decimal, origin: BillingCostOrigin,
        decision: RouterReconciliation | None,
    ) -> None:
        if not await User.exists_by_id(operation.user_id):
            raise ValueError("Router billing principal not found")
        usage_type = {
            "embeddings": UsageType.EMBEDDING_REQUEST,
            "rerank": UsageType.RERANK_REQUEST,
        }.get(operation.endpoint, UsageType.LLM_REQUEST)
        resource, quantity = "router:inference", 1
        if operation.tariff and operation.tariff.get("source") == PROVIDER_INFERENCE:
            resource = str(operation.tariff["resource"])
            units = operation.tariff["units"]
            if not isinstance(units, int):
                raise ValueError("Missing local quantity")
            quantity = units
            if operation.endpoint.startswith("audio/"):
                usage_type = UsageType.TOOL_CALL
        # The locked operation already guards replay. A conflicting usage row must
        # abort settlement instead of accepting a charge from another operation.
        operation.usage_id = await self._record_locked_usage(
            user_id=operation.user_id, company=company, resource_name=resource, usage_type=usage_type, quantity=quantity,
            cost=charge, cost_origin=origin, span_id=operation.operation_id, rule_id="router:inference",
            metadata={
                "operation_id": operation.operation_id, "project_id": operation.project_id,
                "model": operation.model_id, "endpoint": operation.endpoint,
                "tariff": operation.tariff, "receipt": operation.receipt, "charge_rub": str(charge),
                "reconciliation": decision.decision if decision is not None else None,
            },
        )
        operation.state = "settled"
        operation.held_rub = Decimal(0)
        operation.charged_rub = charge

    async def get_effective_resource_base_prices(self) -> dict[str, dict[str, float]]:
        merged = copy.deepcopy(self._resource_base_prices_static)
        override = await BillingResourcePrice.catalog_for_company(PLATFORM_PRICE_COMPANY_ID)
        for category, resources in override.items():
            bucket = merged.setdefault(category, {})
            bucket.update(resources)
        _ = merged.pop("tool", None)
        return merged

    def get_static_resource_base_prices(self) -> dict[str, dict[str, float]]:
        return copy.deepcopy(self._resource_base_prices_static)

    def _tariff_multiplier(self, plan: TariffPlan, category: str, resource: str) -> float:
        factors = self._tariff_prices.get(plan, {}).get(category, {})
        return factors.get(resource, factors.get("*", 1.0))

    def get_tariff_multipliers_for_plan(
        self, plan: TariffPlan, catalog: dict[str, dict[str, float]],
    ) -> dict[str, dict[str, float]]:
        """Include the resolved factor of each displayed resource, including plan defaults."""
        resolved = copy.deepcopy(self._tariff_prices.get(plan, {}))
        for category, resources in catalog.items():
            bucket = resolved.setdefault(category, {})
            for resource in resources:
                bucket[resource] = self._tariff_multiplier(plan, category, resource)
        return resolved

    def apply_tariff_multipliers_to_base_prices(
        self,
        base_prices: dict[str, dict[str, float]],
        plan: TariffPlan,
    ) -> dict[str, dict[str, float]]:
        return {
            category: {
                resource: float(self._tariff_unit(plan, category, resource, base_cost))
                for resource, base_cost in resources.items()
            }
            for category, resources in base_prices.items() if category != "tool"
        }

    def _tariff_unit(self, plan: TariffPlan, category: str, resource: str, base_cost: float) -> Decimal:
        multiplier = self._tariff_multiplier(plan, category, resource)
        return Decimal(effective_rate(str(base_cost), str(multiplier)))

    async def get_effective_resource_base_prices_for_company(self, company_id: str) -> dict[str, dict[str, float]]:
        merged = await self.get_effective_resource_base_prices()
        override = await BillingResourcePrice.catalog_for_company(company_id)
        for category, resources in override.items():
            bucket = merged.setdefault(category, {})
            bucket.update(resources)
        _ = merged.pop("tool", None)
        return merged

    async def platform_price_override(self) -> dict[str, dict[str, float]] | None:
        catalog = await BillingResourcePrice.catalog_for_company(PLATFORM_PRICE_COMPANY_ID)
        if not catalog:
            return None
        return catalog

    async def company_price_override(self, company_id: str) -> dict[str, dict[str, float]] | None:
        catalog = await BillingResourcePrice.catalog_for_company(company_id)
        if not catalog:
            return None
        return catalog

    async def save_resource_price_catalog(
        self,
        company_id: str,
        catalog: dict[str, dict[str, float]],
    ) -> None:
        await BillingResourcePrice.replace_catalog(company_id, catalog)

    async def load_settlement_rules_document(self) -> SettlementRulesDocument:
        """Глобальный каталог платформы. Джоба и API компании читают свой документ."""
        row = await BillingSettlementRules.for_scope(PLATFORM_SETTLEMENT_RULES_ID)
        if row is None:
            return SettlementRulesDocument()
        return parse_settlement_rules_json(json.dumps(row.document))

    @staticmethod
    async def stored_settlement_rules(company_id: str) -> SettlementRulesDocument | None:
        if not company_id:
            raise ValueError('company_id is required for settlement rules')
        row = await BillingSettlementRules.for_scope(company_id)
        if row is None:
            return None
        existing = parse_settlement_rules_json(json.dumps(row.document))
        return existing if existing.rules else None

    async def load_settlement_rules_document_for_company(self, company_id: str) -> SettlementRulesDocument:
        """
        Правила settlement компании в ``billing_settlement_rules``.

        Строки нет или rules пустой — пишется кодовый дефолт.
        Глобальный документ ``platform`` сюда не подмешивается.
        """
        existing = await self.stored_settlement_rules(company_id)
        if existing is not None:
            return existing

        fresh = default_settlement_rules_document()
        await BillingSettlementRules.save_document(
            company_id,
            company_id,
            require_json_object(fresh.model_dump(mode="json"), "settlement_rules"),
        )
        return fresh

    async def ensure_settlement_rules_materialized_for_all_companies(self, *, limit: int = 50_000) -> int:
        """
        Для каждой компании вызывает load_settlement_rules_document_for_company:
        отсутствующий или пустой документ заменяется кодовым дефолтом.
        """
        companies = await Company.list(limit=limit)
        for company in companies:
            _ = await self.load_settlement_rules_document_for_company(company.company_id)
        return len(companies)

    async def save_settlement_rules_document_for_company(
        self,
        company_id: str,
        document: SettlementRulesDocument,
    ) -> None:
        if not company_id:
            raise ValueError('company_id is required')
        await BillingSettlementRules.save_document(
            company_id,
            company_id,
            require_json_object(document.model_dump(mode="json"), "settlement_rules"),
        )

    async def record_usage(
        self,
        user: User,
        company: Company,
        resource_name: str,
        cost: float | Decimal,
        usage_type: UsageType = UsageType.TOOL_CALL,
        quantity: int = 1,
        metadata: JsonObject | None = None,
        cost_origin: BillingCostOrigin = COST_ORIGIN_PLATFORM,
        span_id: str | None = None,
        rule_id: str | None = None,
    ) -> str:
        """Записывает использование ресурса. Возвращает usage_id.

        ``cost_origin``:

        - ``platform`` — стандартное списание с баланса компании.
        - ``company`` — компания платит сама (BYOK / custom провайдер); запись создаётся
          с ``cost=0``, баланс и ``current_month_spent`` не трогаются. Метка фиксируется
          в metadata записи, чтобы аналитика видела факт использования и провайдера.
        """

        if span_id is not None and rule_id is not None:
            settled = await UsageRecord.by_span_and_rule(span_id, rule_id)
            if settled is not None:
                return settled.usage_id

        try:
            async with atomic(using="shared"):
                current = await Company.lock_by_id(company.company_id)
                usage_id = await self._record_locked_usage(
                    user_id=user.user_id, company=current, resource_name=resource_name, cost=cost,
                    usage_type=usage_type, quantity=quantity, metadata=metadata,
                    cost_origin=cost_origin, span_id=span_id, rule_id=rule_id,
                )
        except UniqueViolationError:
            if span_id is None or rule_id is None:
                raise
            settled = await UsageRecord.by_span_and_rule(span_id, rule_id)
            if settled is None:
                raise
            return settled.usage_id

        company.balance = current.balance
        company.current_month_spent = current.current_month_spent
        company.balance_version = current.balance_version
        company.billing_period_start = current.billing_period_start
        return usage_id

    @staticmethod
    async def _record_locked_usage(
        *, user_id: str, company: Company, resource_name: str, cost: Decimal | float, usage_type: UsageType,
        quantity: int, metadata: JsonObject | None, cost_origin: BillingCostOrigin,
        span_id: str | None, rule_id: str | None,
    ) -> str:
        """Write once in the caller's shared transaction with the company already locked."""
        context = get_context()
        session_id = context.session_id if context else None

        is_company = cost_origin == COST_ORIGIN_COMPANY
        effective_cost = Decimal(0) if is_company else Decimal(str(cost))
        if not effective_cost.is_finite() or effective_cost < 0:
            raise ValueError("Invalid usage cost")

        record_metadata: JsonObject = dict(metadata) if metadata is not None else {}
        record_metadata["cost_origin"] = cost_origin

        usage_record = UsageRecord(
            usage_id=str(uuid.uuid4()),
            user_id=user_id,
            company_id=company.company_id,
            session_id=session_id,
            usage_type=usage_type,
            resource_name=resource_name,
            cost=effective_cost,
            quantity=quantity,
            metadata=record_metadata,
            span_id=span_id,
            rule_id=rule_id,
        )

        _ = await UsageRecord.set(usage_record)
        if effective_cost != 0:
            await company.post_locked_balance_delta(
                -effective_cost, kind="usage", reference=usage_record.usage_id, actor_id=user_id,
            )

        logger.info(
            "billing.usage_id.cost_origin",
            usage_id=usage_record.usage_id,
            usage_type=usage_type.value,
            effective_cost=effective_cost,
            cost_origin=cost_origin,
        )

        return usage_record.usage_id

    async def settle_span_rule_charge(
        self,
        *,
        span: Span,
        rule: SettlementRule,
        settlement: SpanBillingSettlement,
    ) -> str:
        """Списание по одному правилу; идемпотентность по (span_id, rule.rule_id)."""
        span_id = span.span_id
        prev = await settlement.get_usage_id(span_id, rule.rule_id)
        if prev is not None:
            return prev
        if trace_attr.ATTR_BILLING_RECONCILIATION_REASON in span.attributes:
            raise ValueError(f"span {span_id}: usage requires reconciliation")

        company_id = span.company_id
        if not company_id:
            raise ValueError(f"span {span_id}: span column has no company_id")

        uid = span.user_id
        if not uid:
            raise ValueError(f"span {span_id}: span column has no user_id")

        user = await User.get(uid)
        if user is None:
            raise ValueError(f"span {span_id}: user {uid} not found")

        company = await Company.get(company_id)
        if company is None:
            raise ValueError(f"span {span_id}: company {company_id} not found")

        usage_type = rule.usage_type
        resource_name = rule.resolve_resource_name(span)
        cost_origin = span.billing_cost_origin_or_default()
        quoted = rule.quantity_from == f"attr:{trace_attr.ATTR_BILLING_SETTLEMENT_QUANTITY_RUB}"
        quantity = 1 if quoted else quantity_from_span(rule.quantity_from, span)
        cost = Decimal(0)
        if quantity > 0 and cost_origin == COST_ORIGIN_PLATFORM:
            if quoted:
                if resource_name != "billing:rub":
                    raise ValueError("A final RUB amount requires billing:rub")
                value = span.attributes.get(trace_attr.ATTR_BILLING_SETTLEMENT_QUANTITY_RUB)
                if isinstance(value, bool) or not isinstance(value, (str, int, float)):
                    raise ValueError("Missing final RUB amount")
                cost = Decimal(str(value))
                if not cost.is_finite() or cost < 0:
                    raise ValueError("Invalid final RUB amount")
            elif resource_name == "llm:*" and rule.quantity_from == f"attr:{trace_attr.ATTR_LLM_TOTAL_TOKENS}":
                cost = await self._llm_token_cost(company, span, quantity)
            else:
                cost = unit_total(await self._unit_cost_for_company(company, resource_name), quantity)

        custom_pid = span.billing_custom_provider_id()
        meta: JsonObject = {
            "span_id": span_id,
            "trace_id": span.trace_id,
            "rule_id": rule.rule_id,
            "settlement_source": "span_billing_job",
        }
        if usage_type == UsageType.LLM_REQUEST:
            for key in (
                trace_attr.ATTR_LLM_MODEL,
                trace_attr.ATTR_LLM_PROVIDER,
                trace_attr.ATTR_LLM_PROVIDER_REPORTED_COST,
                trace_attr.ATTR_LLM_PROVIDER_UPSTREAM_INFERENCE_COST,
                trace_attr.ATTR_LLM_INPUT_TOKENS,
                trace_attr.ATTR_LLM_OUTPUT_TOKENS,
                trace_attr.ATTR_LLM_CACHE_READ_TOKENS,
                trace_attr.ATTR_LLM_CACHE_WRITE_TOKENS,
                trace_attr.ATTR_LLM_CACHE_WRITE_5M_TOKENS,
                trace_attr.ATTR_LLM_CACHE_WRITE_1H_TOKENS,
                trace_attr.ATTR_LLM_CACHE_WRITE_30M_TOKENS,
                trace_attr.ATTR_LLM_CACHE_WRITE_12H_TOKENS,
                trace_attr.ATTR_BILLING_RATE_ID,
                trace_attr.ATTR_BILLING_RATE_DATE,
                trace_attr.ATTR_BILLING_RUB_PER_USD,
                trace_attr.ATTR_BILLING_TARIFF_PLAN,
                trace_attr.ATTR_BILLING_TARIFF_MULTIPLIER,
                trace_attr.ATTR_BILLING_SETTLEMENT_QUANTITY_RUB,
            ):
                if key in span.attributes:
                    meta[key] = span.attributes[key]
        if quantity == 0:
            meta["settlement_skipped"] = "zero_quantity"
        if custom_pid is not None:
            meta["custom_provider_id"] = custom_pid

        usage_id = await self.record_usage(
            user,
            company,
            resource_name,
            cost,
            usage_type=usage_type,
            quantity=quantity,
            metadata=meta,
            cost_origin=cost_origin,
            span_id=span_id,
            rule_id=rule.rule_id,
        )
        return usage_id

    async def settle_pending_span_in_job(
        self,
        *,
        span: Span,
        settlement: SpanBillingSettlement,
        rules_doc: SettlementRulesDocument,
    ) -> int:
        """
        Один span из джобы: N списаний по совпавшим правилам.
        Возвращает число успешных вызовов record_usage (0 если уже всё списано или нет матча).
        """
        if not rules_doc.rules:
            raise ValueError("settlement rules document must contain at least one enabled rule")

        matched = (
            [SANDBOX_COMPUTE_RULE]
            if span.operation_name == SANDBOX_COMPUTE_RULE.match.operation_name_equals
            else resolve_matched_rules_by_priority_asc(rules_doc, span)
        )
        if not matched:
            logger.warning("billing.settlement.span_id.operation_name", span_id=span.span_id, operation_name=span.operation_name)
            return 0

        count = 0
        for rule in matched:
            before = await settlement.get_usage_id(span.span_id, rule.rule_id)
            if before is not None:
                continue
            _ = await self.settle_span_rule_charge(
                span=span,
                rule=rule,
                settlement=settlement,
            )
            count += 1
        return count

    async def _unit_cost_for_company(self, company: Company, resource_name: str) -> Decimal:
        if resource_name == COMPUTE_RESOURCE:
            return Decimal(str(PRICE_PER_SECOND)) / 1000
        if ":" not in resource_name:
            raise ValueError(f"Invalid resource_name format: {resource_name}. Expected 'category:resource'")

        category, resource = resource_name.split(":", 1)
        if category == "tool":
            return Decimal(0)

        base_prices = await self.get_effective_resource_base_prices_for_company(company.company_id)
        unit = self.catalog_unit(base_prices, company.tariff_plan, category, resource)
        return Decimal(0) if unit is None else unit

    def catalog_unit(
        self, catalog: dict[str, dict[str, float]], plan: TariffPlan, category: str, resource: str,
    ) -> Decimal | None:
        """Resolve the same exact/wildcard price for a quote and a charge. An explicit zero is a price."""
        prices = catalog.get(category, {})
        base = prices.get(resource, prices.get("*"))
        return None if base is None else self._tariff_unit(plan, category, resource, base)

    async def _token_tariff(self, company: Company) -> TokenTariff:
        catalog = await self.get_effective_resource_base_prices_for_company(company.company_id)
        return self.token_tariff(company.tariff_plan, catalog)

    def token_tariff(self, plan: TariffPlan, catalog: dict[str, dict[str, float]]) -> TokenTariff:
        return TokenTariff.from_catalog(plan, catalog.get("llm", {}), self._tariff_prices.get(plan, {}).get("llm", {}))

    async def _llm_token_cost(self, company: Company, span: Span, total: int) -> Decimal:
        """Ввод включает чтение и запись кеша. Каждая единица оплачивается один раз."""
        def counter(key: str) -> int:
            return quantity_from_span(f"attr:{key}", span) if key in span.attributes else 0

        output = counter(trace_attr.ATTR_LLM_OUTPUT_TOKENS)
        prompt = total - output
        if trace_attr.ATTR_LLM_INPUT_TOKENS in span.attributes and counter(trace_attr.ATTR_LLM_INPUT_TOKENS) != prompt:
            raise ValueError("Inconsistent LLM token counts")
        def optional(key: str) -> int | None:
            return counter(key) if key in span.attributes else None

        tariff = await self._token_tariff(company)
        return tariff.quote(
            prompt, output, optional(trace_attr.ATTR_LLM_CACHE_READ_TOKENS),
            optional(trace_attr.ATTR_LLM_CACHE_WRITE_TOKENS),
            write_5m=optional(trace_attr.ATTR_LLM_CACHE_WRITE_5M_TOKENS),
            write_1h=optional(trace_attr.ATTR_LLM_CACHE_WRITE_1H_TOKENS),
            write_30m=optional(trace_attr.ATTR_LLM_CACHE_WRITE_30M_TOKENS),
            write_12h=optional(trace_attr.ATTR_LLM_CACHE_WRITE_12H_TOKENS),
        ).total

    async def get_resource_cost_for_company(self, company: Company, resource_name: str) -> float:
        """Получает стоимость единицы ресурса с учётом базового прайса (global + company) и тарифа."""
        unit = await self._unit_cost_for_company(company, resource_name)
        logger.debug(
            "billing.event",
            resource_name=resource_name,
            company_id=company.company_id,
            unit=unit,
        )
        return float(unit)

    async def get_company_usage_stats(self, company_id: str) -> CompanyUsageStats:
        """Получает статистику использования компании за месяц (оптимизировано)"""

        current_month = utcnow().replace(day=1, hour=0, minute=0, second=0, microsecond=0)

        all_usage_records = await UsageRecord.list_unordered_since(company_id, current_month)

        stats: CompanyUsageStats = {
            "total_cost": 0.0,
            "total_calls": 0,
            "by_resource": {},
            "by_user": {},
        }

        user_ids: set[str] = set()

        for record in all_usage_records:
            stats["total_cost"] += float(record.cost)
            calls = 1 if record.resource_name == COMPUTE_RESOURCE else record.quantity
            stats["total_calls"] += calls

            # По ресурсам
            if record.resource_name not in stats["by_resource"]:
                stats["by_resource"][record.resource_name] = {"cost": 0.0, "calls": 0}
            stats["by_resource"][record.resource_name]["cost"] += float(record.cost)
            stats["by_resource"][record.resource_name]["calls"] += calls

            # По пользователям
            if record.user_id not in stats["by_user"]:
                stats["by_user"][record.user_id] = {"cost": 0.0, "calls": 0, "user_name": None}
            stats["by_user"][record.user_id]["cost"] += float(record.cost)
            stats["by_user"][record.user_id]["calls"] += calls
            user_ids.add(record.user_id)

        if user_ids:
            users_dict = await User.get_many(list(user_ids))
            for user_id in user_ids:
                if user_id in users_dict:
                    stats["by_user"][user_id]["user_name"] = users_dict[user_id].name
                else:
                    stats["by_user"][user_id]["user_name"] = user_id

        return stats

    async def reset_monthly_billing(self, company_id: str):
        """Сбрасывает месячный биллинг компании (вызывается в начале месяца)"""

        if await Company.start_billing_period(company_id):
            logger.info("billing.monthly_reset", company_id=company_id)
