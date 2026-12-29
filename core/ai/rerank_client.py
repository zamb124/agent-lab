from __future__ import annotations

from typing import cast as type_cast

from httpx2 import RequestError, Response, TimeoutException
from pydantic import ValidationError

import core.tracing.attributes as trace_attributes
from core.ai.inference import count_input_tokens, invoke
from core.ai.models import AICostOrigin
from core.ai.retrieval_contracts import RerankResponseBody
from core.billing.exceptions import BillingBalanceBlockedError
from core.context import get_context
from core.models.billing_models import UsageType
from core.tracing.operation_span import traced_operation
from core.types import JsonValue, require_json_value


class AIRerankerClientError(Exception):
    def __init__(self, status_code: int, detail: JsonValue) -> None:
        if status_code not in (422, 503):
            raise ValueError("AIRerankerClientError allows only status_code 422 or 503")
        self.status_code: int = status_code
        self.detail: JsonValue = detail
        super().__init__(str(detail))


def _response_body_as_detail(response: Response) -> JsonValue:
    try:
        return require_json_value(type_cast(JsonValue, response.json()), "reranker error response")
    except Exception:
        text = response.text
        return {"message": text[:8000] if text else ""}


class AIRerankerHTTPClient:
    def __init__(
        self,
        *,
        timeout_seconds: float = 60.0,
        cost_origin: AICostOrigin = "platform",
        model: str,
        provider: str,
    ) -> None:
        self._timeout_seconds: float = timeout_seconds
        self.cost_origin: AICostOrigin = cost_origin
        self.model: str = model
        self.provider: str = provider

    def count_tokens(self, query: str, passages: list[str]) -> int:
        return count_input_tokens([query, *passages])

    async def _record_usage_span(self, token_count: int) -> None:
        """Record token counts for tracing. Router owns pricing and settlement."""
        context = get_context()
        if context is None or context.active_company is None:
            raise ValueError('Rerank: Context with active_company is required for billing')
        resource = self.model
        is_company = self.cost_origin == "company"
        resource_name = "rerank:byok" if is_company else f"rerank:{resource}"
        async with traced_operation(
            f"rerank.{resource}",
            event_type="rag.rerank",
            operation_category="rag",
            billing_usage_type=UsageType.RERANK_REQUEST.value,
            billing_resource_name=resource_name,
            billing_quantity=token_count,
            billing_pending_settlement=False,
            billing_cost_origin=self.cost_origin,
            extra_attributes={
                trace_attributes.ATTR_TENANT_COMPANY_ID: context.active_company.company_id,
                trace_attributes.ATTR_USER_ID: context.user.user_id,
                "platform.rerank.model": resource,
                "platform.rerank.tokens": token_count,
            },
        ):
            pass

    async def rerank_scores(
        self,
        query: str,
        passages: list[str],
        *, generation: str | None = None,
    ) -> list[float]:
        if not passages:
            return []
        try:
            response = await invoke(
                "rerank", {"query": query, "passages": passages, "model": self.model}, timeout=self._timeout_seconds,
                target_generation=generation, provider=self.provider, byok=self.cost_origin == "company",
            )
        except TimeoutException as e:
            raise AIRerankerClientError(
                status_code=503,
                detail={"reason": "timeout", "message": str(e)},
            ) from e
        except RequestError as e:
            raise AIRerankerClientError(
                status_code=503,
                detail={"reason": "request_error", "message": str(e)},
            ) from e

        if response.status_code == 402 and self.cost_origin == "platform":
            raise BillingBalanceBlockedError("Router declined the platform rerank charge")
        if response.status_code == 503:
            raise AIRerankerClientError(
                status_code=503,
                detail=_response_body_as_detail(response),
            )
        if response.status_code == 422:
            raise AIRerankerClientError(
                status_code=422,
                detail=_response_body_as_detail(response),
            )
        if response.status_code != 200:
            detail = _response_body_as_detail(response)
            if response.status_code >= 500:
                raise AIRerankerClientError(status_code=503, detail=detail)
            raise AIRerankerClientError(status_code=422, detail=detail)

        try:
            scores = RerankResponseBody.model_validate_json(response.content).scores
        except ValidationError:
            raise AIRerankerClientError(
                status_code=422, detail={"reason": "invalid_rerank_response"},
            ) from None

        if len(scores) != len(passages):
            raise AIRerankerClientError(
                status_code=422,
                detail={
                    "reason": "scores_length_mismatch",
                    "expected": len(passages),
                    "got": len(scores),
                },
            )

        await self._record_usage_span(self.count_tokens(query, passages))
        return scores


__all__ = ["AIRerankerClientError", "AIRerankerHTTPClient"]
