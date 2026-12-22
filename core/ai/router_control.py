"""Control boundary after authorization. Caller identity and prices never come from the payload."""

from collections.abc import Callable
from datetime import timedelta
from uuid import UUID

from pydantic import StrictBool

from core.billing.router import (
    Counter,
    Digest,
    Identifier,
    RouterAdmission,
    RouterBinding,
    RouterReceipt,
)
from core.billing.service import BillingService
from core.http.router_egress import NetworkPath, RouterEgress
from core.models.base import StrictBaseModel
from core.models.identity_models import Company
from core.models.router_operation import RouterOperation
from core.types import JsonObject, model_json_object


class RouterCall(StrictBaseModel):
    operation_id: UUID
    request_digest: Digest
    wire_digest: Digest | None = None
    idempotency_digest: Digest | None
    endpoint: Identifier
    api_version: str | None
    model: Identifier
    fields: list[str]
    stream: StrictBool
    pricing_dimensions: JsonObject
    body_bytes: Counter
    max_tokens: Counter | None

    def bind(self, binding: RouterBinding) -> RouterAdmission:
        return RouterAdmission(
            operation_id=self.operation_id, request_digest=self.request_digest,
            idempotency_digest=self.idempotency_digest, endpoint=self.endpoint, model_id=self.model,
            user_id=binding.user_id, company_id=binding.company_id, project_id=binding.project_id,
            principal_id=binding.principal_id, connection_revision=binding.connection_revision,
            free_pool=binding.free_pool, cost_origin=binding.cost_origin, maximum_usd=binding.maximum_usd,
            maximum_token_rub=binding.maximum_token_rub, daily_limit_rub=binding.daily_limit_rub,
        )


class RouterControl:
    def __init__(self, billing: BillingService, egress: RouterEgress, *, max_rate_age: timedelta) -> None:
        self.billing: BillingService = billing
        self.egress: RouterEgress = egress
        self.max_rate_age: timedelta = max_rate_age

    async def admit[T](
        self, company_id: str, path: NetworkPath, authorize: Callable[[Company], tuple[RouterAdmission, T]],
        *, previous: NetworkPath | None = None,
    ) -> tuple[RouterOperation, T]:
        self.egress.validate(path, None, failed=False)
        return await self.billing.admit_router_operation(
            company_id, authorize, max_age=self.max_rate_age, network_path=model_json_object(path),
            replacing=model_json_object(previous) if previous is not None else None,
        )

    async def finish(self, receipt: RouterReceipt) -> RouterOperation:
        operation = await RouterOperation.get(str(receipt.operation_id))
        if operation is None or operation.network_path is None:
            raise ValueError("Missing Router network binding")
        path = NetworkPath.model_validate(operation.network_path)
        if bool(receipt.proxy_attempt) != bool(path.failed_proxy):
            raise ValueError("Stale Router proxy attempt")
        failed = receipt.proxy_connect_failed is True
        self.egress.validate(path, receipt.proxy_connect_us, failed=failed)
        settled, fresh = await self.billing.settle_router_operation(
            operation.company_id, receipt, expected_path=operation.network_path,
        )
        if fresh:
            await self.egress.observe(path, receipt.proxy_connect_us, failed=failed)
        return settled
