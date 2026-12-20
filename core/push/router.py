"""
API endpoints для управления push-подписками
"""

from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request

from core.context import get_context
from core.logging import get_logger
from core.models.identity_models import SYSTEM_COMPANY_ID
from core.push.channels import get_push_channels
from core.push.delivery import PushReport, deliver_push
from core.push.message import PushMessage
from core.push.models import PushSubscription
from core.push.products import product_catalog
from core.push.schemas import (
    PushSuccessResponse,
    SubscribeRequest,
    SubscribeResponse,
    TestPushRequest,
    TestPushResponse,
    VapidPublicKeyResponse,
)
from core.websocket.publisher import Notification, NotificationType

logger = get_logger(__name__)

router = APIRouter(prefix="/api/push", tags=["push"])


@router.get("/vapid-public-key", response_model=VapidPublicKeyResponse)
async def get_vapid_public_key() -> VapidPublicKeyResponse:
    """Получить публичный VAPID ключ для подписки"""
    web_push = get_push_channels().web_push
    if web_push is None:
        raise HTTPException(status_code=503, detail="Push notifications are not configured")

    return VapidPublicKeyResponse(publicKey=web_push.vapid_public_key)


@router.post("/subscribe", response_model=SubscribeResponse)
async def subscribe(request: Request, body: SubscribeRequest) -> SubscribeResponse:
    """Подписаться на push-уведомления (web_vapid, ios_apns или android_fcm)."""
    user_id = _require_current_user_id()

    app_id = body.keys.get("app_id")
    if app_id and product_catalog().product(body.endpoint.partition(":")[0], app_id) is None:
        raise HTTPException(status_code=422, detail="Unknown application for push transport")

    raw_user_agent = request.headers.get("user-agent")
    user_agent = raw_user_agent[:512] if raw_user_agent is not None else None

    subscription = await PushSubscription.upsert_by_endpoint(
        user_id=user_id,
        endpoint=body.endpoint,
        keys=body.keys,
        platform=body.platform,
        user_agent=user_agent,
    )

    logger.info(
        "push.subscription.upsert.user.transport",
        user=user_id,
        transport=body.transport,
        platform=body.platform,
    )
    return SubscribeResponse(success=True, subscription_id=subscription.push_subscription_id)


@router.delete("/subscriptions/{subscription_id}", response_model=PushSuccessResponse)
async def remove_subscription(subscription_id: str) -> PushSuccessResponse:
    """Отписка без передачи токена устройства в URL."""
    _ = await PushSubscription.delete_by_user_and_id(_require_current_user_id(), subscription_id)
    return PushSuccessResponse(success=True)


@router.delete("/unsubscribe", response_model=PushSuccessResponse)
async def unsubscribe(
    endpoint: str,
) -> PushSuccessResponse:
    """Отписаться от push-уведомлений"""
    user_id = _require_current_user_id()

    deleted = await PushSubscription.delete_by_user_and_endpoint(
        user_id=user_id,
        endpoint=endpoint,
    )

    if deleted:
        logger.info("push.subscription.deleted", user_id=user_id)

    return PushSuccessResponse(success=True)


@router.post("/test-send", response_model=TestPushResponse)
async def test_send_push(
    body: TestPushRequest,
) -> TestPushResponse:
    """
    Отправить тестовое push-уведомление самому себе.
    Требует авторизации и наличия подписки.
    """
    user_id = _require_current_user_id()
    if not get_push_channels().any_configured():
        raise HTTPException(status_code=503, detail="Push not configured")
    report = await deliver_push(
        user_id,
        PushMessage.from_notification(
            str(uuid4()),
            Notification(
                title=body.title, message=body.message, action_url="/dashboard",
                service="test", type=NotificationType.SYSTEM, push_products=["*"],
                presentation=body.presentation,
            ),
            recipient_id=user_id, company_id=SYSTEM_COMPANY_ID,
        ),
    )
    if report == PushReport():
        raise HTTPException(status_code=404, detail="No push subscriptions found. Please subscribe first.")
    return TestPushResponse(
        success=report.accepted > 0,
        sent_to_devices=report.accepted,
        expired_subscriptions=report.expired,
        failed=report.failed,
        skipped=report.skipped,
    )


def _require_current_user_id() -> str:
    ctx = get_context()
    if ctx is None:
        raise HTTPException(status_code=401, detail="Unauthorized")
    user_id = ctx.user.user_id.strip()
    if not user_id:
        raise HTTPException(status_code=401, detail="Unauthorized")
    return user_id
