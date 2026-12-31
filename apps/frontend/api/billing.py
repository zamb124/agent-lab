"""REST-зеркало команд `frontend/billing/*`."""

from typing import Annotated

from fastapi import APIRouter, Query, Response

from apps.frontend.di import Di
from apps.frontend.models import (
    BillingHistoryRequest,
    BillingPlanChangeResponse,
    BillingSubscription,
    BillingUsage,
    ChangePlanRequest,
)
from apps.frontend.realtime.billing_operations import (
    op_billing_invoice,
    op_billing_payment_history,
    op_billing_plan_change,
    op_billing_quotes,
    op_billing_subscription,
    op_billing_topup,
    op_billing_topup_quote,
    op_billing_usage,
)
from core.billing.quotes import BillingQuotes
from core.context import require_context
from core.models.payment_models import (
    CreatePaymentRequest,
    CreatePaymentResponse,
    PaymentConfirmation,
    PaymentQuote,
    TransactionResponse,
)
from core.pagination import OffsetPage
from core.websocket import EmptyPayload

router = APIRouter(prefix="/api/billing", tags=["billing"])


@router.get("/quotes", response_model=BillingQuotes)
async def get_billing_quotes(di: Di, response: Response) -> BillingQuotes:
    response.headers["Cache-Control"] = "private, no-store"
    return await op_billing_quotes(EmptyPayload(), user=require_context().user, di=di)


@router.get("/subscription", response_model=BillingSubscription)
async def get_subscription(di: Di) -> BillingSubscription:
    return await op_billing_subscription(EmptyPayload(), user=require_context().user, di=di)


@router.get("/usage", response_model=BillingUsage)
async def get_usage_stats(di: Di) -> BillingUsage:
    return await op_billing_usage(EmptyPayload(), user=require_context().user, di=di)


@router.patch("/plan", response_model=BillingPlanChangeResponse)
async def change_plan(plan_request: ChangePlanRequest, di: Di) -> BillingPlanChangeResponse:
    return await op_billing_plan_change(plan_request, user=require_context().user, di=di)


@router.post("/topup/quote")
async def quote_topup_payment(body: CreatePaymentRequest, di: Di, response: Response) -> PaymentQuote:
    response.headers["Cache-Control"] = "private, no-store"
    return await op_billing_topup_quote(body, user=require_context().user, di=di)


@router.post("/topup")
async def create_topup_payment(body: PaymentConfirmation, di: Di, response: Response) -> CreatePaymentResponse:
    response.headers["Cache-Control"] = "private, no-store"
    return await op_billing_topup(body, user=require_context().user, di=di)


@router.get("/invoices/{number}")
async def get_invoice(number: str, di: Di) -> Response:
    content = await op_billing_invoice(number, user=require_context().user, di=di)
    return Response(content, media_type="application/pdf", headers={
        "Cache-Control": "private, no-store", "Content-Disposition": f'attachment; filename="{number}.pdf"',
    })


@router.get("/history", response_model=OffsetPage[TransactionResponse])
async def get_payment_history(
    di: Di, offset: Annotated[int, Query(ge=0, le=2_147_483_647)] = 0,
) -> OffsetPage[TransactionResponse]:
    return await op_billing_payment_history(
        BillingHistoryRequest(offset=offset), user=require_context().user, di=di,
    )
