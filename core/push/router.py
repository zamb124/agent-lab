"""
API endpoints для управления push-подписками
"""

from fastapi import APIRouter, HTTPException, Request

from core.context import get_context
from core.logging import get_logger
from core.push.channels import get_push_channels
from core.push.delivery import deliver_offline_push
from core.push.models import PushSubscription
from core.push.schemas import (
    PushSuccessResponse,
    SubscribeRequest,
    SubscribeResponse,
    TestPushRequest,
    TestPushResponse,
    VapidPublicKeyResponse,
)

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
    """Подписаться на push-уведомления (web_vapid или ios_apns)."""
    user_id = _require_current_user_id()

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
    channels = get_push_channels()
    if channels.web_push is None and channels.apns_push is None:
        raise HTTPException(status_code=503, detail="Push not configured")

    subscriptions = await PushSubscription.list_by_last_used_at_desc(user_id)
    if not subscriptions:
        raise HTTPException(
            status_code=404,
            detail="No push subscriptions found. Please subscribe first.",
        )

    before = len(subscriptions)
    expired_endpoints = await deliver_offline_push(
        user_id,
        title=body.title,
        message=body.message,
        action_url="/dashboard",
        tag="test_notification",
        priority="normal",
        data={},
    )
    expired_count = len(expired_endpoints)
    sent_ok = before - expired_count

    logger.info(
        "test.push.delivered.user.sent_ok",
        user_id=user_id,
        sent_ok=sent_ok,
        expired=expired_count,
    )

    return TestPushResponse(
        success=True,
        sent_to_devices=sent_ok,
        expired_subscriptions=expired_count,
    )


def _require_current_user_id() -> str:
    ctx = get_context()
    if ctx is None:
        raise HTTPException(status_code=401, detail="Unauthorized")
    user_id = ctx.user.user_id.strip()
    if not user_id:
        raise HTTPException(status_code=401, detail="Unauthorized")
    return user_id
