"""
Ядро логики Push Notifications (A2A Protocol 1.0).
Ранее находилось в idle_worker (с зависимостью от flows). Теперь изолировано в core.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Awaitable, Callable

from a2a.types import (
    DeleteTaskPushNotificationConfigRequest,
    GetTaskPushNotificationConfigRequest,
    ListTaskPushNotificationConfigsRequest,
    ListTaskPushNotificationConfigsResponse,
    Message,
    Part,
    Role,
    StreamResponse,
    TaskPushNotificationConfig,
    TaskStatusUpdateEvent,
)
from google.protobuf.json_format import MessageToDict, ParseDict

from core.a2a import make_task_status, platform_task_state_to_a2a, struct_from_mapping
from core.clients.process_store import ProcessStore
from core.clients.redis_client import RedisClient
from core.http import get_httpx_client
from core.logging import get_logger
from core.test_scope import TEST_SCOPE_HEADER, resolve_test_scope
from core.types import (
    JsonArray,
    JsonObject,
    parse_json_array,
    parse_json_object,
    require_json_object,
)

REDIS_PREFIX = "push_notification:"
REDIS_TTL = 86400 * 7  # 7 суток

logger = get_logger(__name__)


class PushNotificationStore:
    """Конфиги A2A push notification в Redis процесса."""

    def __init__(self, redis_client: RedisClient) -> None:
        self.redis: RedisClient = redis_client


_installed: ProcessStore[PushNotificationStore] = ProcessStore("PushNotificationStore")


def install_push_notification_store(store: PushNotificationStore) -> None:
    _installed.install(store)


def reset_push_notification_store() -> None:
    _installed.reset()


def _redis() -> RedisClient:
    return _installed.require().redis


def _config_to_json(config: TaskPushNotificationConfig) -> str:
    return json.dumps(MessageToDict(config), ensure_ascii=False)


def _config_from_json(data: str) -> TaskPushNotificationConfig:
    payload = parse_json_object(data, "TaskPushNotificationConfig")
    config = TaskPushNotificationConfig()
    _ = ParseDict(dict(payload), config)
    return config


def _config_id_list_from_json(data: str) -> list[str]:
    config_ids: JsonArray = parse_json_array(data, "push notification config ids")
    result: list[str] = []
    for config_id in config_ids:
        if not isinstance(config_id, str):
            raise ValueError("push notification config ids must be strings")
        result.append(config_id)
    return result


def _config_id_list_to_json(config_ids: list[str]) -> str:
    return json.dumps(config_ids)


async def _load_config_ids(redis: RedisClient, task_id: str) -> list[str]:
    existing = await redis.get(f"{REDIS_PREFIX}{task_id}:configs")
    if existing is None:
        return []
    return _config_id_list_from_json(existing)


async def set_push_config(params: TaskPushNotificationConfig) -> TaskPushNotificationConfig:
    """Сохраняет конфигурацию push notification (CreateTaskPushNotificationConfig)."""
    redis = _redis()

    task_id = params.task_id.strip()
    if not task_id:
        raise ValueError("TaskPushNotificationConfig.task_id is required")
    url = params.url.strip()
    if not url:
        raise ValueError("TaskPushNotificationConfig.url is required")

    config_id = params.id.strip() if params.id else str(uuid.uuid4())
    stored_config = TaskPushNotificationConfig(
        task_id=task_id,
        id=config_id,
        url=url,
        token=params.token,
    )
    if params.HasField("authentication"):
        stored_config.authentication.CopyFrom(params.authentication)
    if params.tenant:
        stored_config.tenant = params.tenant

    key = f"{REDIS_PREFIX}{task_id}:{config_id}"
    _ = await redis.set(key, _config_to_json(stored_config), ttl=REDIS_TTL)

    configs_key = f"{REDIS_PREFIX}{task_id}:configs"
    config_ids = await _load_config_ids(redis, task_id)
    if config_id not in config_ids:
        config_ids.append(config_id)
        _ = await redis.set(configs_key, _config_id_list_to_json(config_ids), ttl=REDIS_TTL)

    logger.info("push.config.saved", task_id=task_id, config_id=config_id)
    return stored_config


async def get_push_config(
    params: GetTaskPushNotificationConfigRequest,
) -> TaskPushNotificationConfig | None:
    """Получает конфигурацию push notification."""
    redis = _redis()
    task_id = params.task_id.strip()
    if not task_id:
        raise ValueError("GetTaskPushNotificationConfigRequest.task_id is required")
    config_id = params.id.strip() if params.id else ""

    if config_id:
        key = f"{REDIS_PREFIX}{task_id}:{config_id}"
        data = await redis.get(key)
        return _config_from_json(data) if data is not None else None

    config_ids = await _load_config_ids(redis, task_id)
    if not config_ids:
        return None

    key = f"{REDIS_PREFIX}{task_id}:{config_ids[0]}"
    data = await redis.get(key)
    return _config_from_json(data) if data is not None else None


async def list_push_configs(
    params: ListTaskPushNotificationConfigsRequest,
) -> ListTaskPushNotificationConfigsResponse:
    """Список конфигураций для задачи (cursor pageToken)."""
    redis = _redis()
    task_id = params.task_id.strip()
    if not task_id:
        raise ValueError("ListTaskPushNotificationConfigsRequest.task_id is required")

    config_ids = await _load_config_ids(redis, task_id)
    if not config_ids:
        return ListTaskPushNotificationConfigsResponse()

    offset = 0
    if params.page_token.strip():
        try:
            offset = int(params.page_token.strip())
        except ValueError as exc:
            raise ValueError("Invalid page_token for ListTaskPushNotificationConfigs") from exc
        if offset < 0:
            raise ValueError("page_token must be >= 0")

    page_size = params.page_size if params.page_size > 0 else 50
    if page_size > 200:
        page_size = 200

    slice_ids = config_ids[offset : offset + page_size]
    result = ListTaskPushNotificationConfigsResponse()
    for cid in slice_ids:
        key = f"{REDIS_PREFIX}{task_id}:{cid}"
        data = await redis.get(key)
        if data is not None:
            result.configs.append(_config_from_json(data))

    next_offset = offset + page_size
    if next_offset < len(config_ids):
        result.next_page_token = str(next_offset)
    return result


async def delete_push_config(params: DeleteTaskPushNotificationConfigRequest) -> None:
    """Удаляет конфигурацию push notification."""
    redis = _redis()
    task_id = params.task_id.strip()
    config_id = params.id.strip()
    if not task_id:
        raise ValueError("DeleteTaskPushNotificationConfigRequest.task_id is required")
    if not config_id:
        raise ValueError("DeleteTaskPushNotificationConfigRequest.id is required")

    key = f"{REDIS_PREFIX}{task_id}:{config_id}"
    _ = await redis.delete(key)

    configs_key = f"{REDIS_PREFIX}{task_id}:configs"
    existing = await redis.get(configs_key)
    if existing is not None:
        config_ids = _config_id_list_from_json(existing)
        if config_id in config_ids:
            config_ids.remove(config_id)
            _ = await redis.set(configs_key, _config_id_list_to_json(config_ids), ttl=REDIS_TTL)

    logger.info("push.config.deleted", task_id=task_id, config_id=config_id)


async def send_webhook(
    url: str,
    payload: JsonObject,
    token: str | None = None,
    credentials: str | None = None,
) -> JsonObject:
    """Отправляет webhook."""
    headers = {"Content-Type": "application/json"}

    test_scope = resolve_test_scope()
    if test_scope is not None:
        headers[TEST_SCOPE_HEADER] = test_scope

    if token:
        headers["Authorization"] = f"Bearer {token}"
    elif credentials:
        headers["Authorization"] = credentials

    async with get_httpx_client(timeout=30.0) as client:
        response = await client.post(url, json=payload, headers=headers)

        if response.status_code >= 400:
            raise RuntimeError(f"Webhook {url} returned {response.status_code}")

        logger.info("push.notification.sent", url=url)
        return {"success": True, "status_code": response.status_code}


async def process_send_task_update(
    task_id: str,
    context_id: str,
    state: str,
    message: str | None,
    is_final: bool,
    webhook_trigger_func: Callable[
        [str, JsonObject, str | None, str | None],
        Awaitable[None],
    ],
) -> None:
    """Отправляет уведомление всем подписчикам задачи (A2A 1.0 StreamResponse body)."""
    list_req = ListTaskPushNotificationConfigsRequest(task_id=task_id)
    listed = await list_push_configs(list_req)
    configs = list(listed.configs)

    if not configs:
        return

    a2a_state = platform_task_state_to_a2a(state)
    status = make_task_status(a2a_state)
    if message is not None:
        status.message.CopyFrom(
            Message(
                message_id=str(uuid.uuid4()),
                role=Role.ROLE_AGENT,
                parts=[Part(text=message)],
            )
        )
    event = TaskStatusUpdateEvent(
        task_id=task_id,
        context_id=context_id,
        status=status,
    )
    event.metadata.CopyFrom(struct_from_mapping({"final": is_final}))
    stream = StreamResponse(status_update=event)
    # Webhook body = StreamResponse ProtoJSON (statusUpdate/...), без 0.3 method name.
    payload = require_json_object(MessageToDict(stream), "StreamResponse")

    for config in configs:
        credentials: str | None = None
        if config.HasField("authentication") and config.authentication.credentials:
            credentials = config.authentication.credentials
        token = config.token if config.token else None
        await webhook_trigger_func(config.url, payload, token, credentials)
