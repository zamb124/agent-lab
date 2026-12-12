"""Единая точка резолва канала: FGA до existence, tenant из строки канала.

Tenant канала — ``channel.company_id`` компании-владельца: placement данных,
не ACL. Доступ решает только OpenFGA; активная компания пользователя в
объектных операциях канала не участвует.
"""

from __future__ import annotations

from dataclasses import dataclass

from apps.sync.models.channel import SyncChannel
from core.authz.models import AuthzObject
from core.authz.service import AuthzService
from core.websocket import WsCommandError


@dataclass(frozen=True, slots=True)
class ChannelScope:
    channel: SyncChannel
    tenant_company_id: str


async def require_channel_scope(
    channel_id: str,
    *,
    user_id: str,
    authz: AuthzService,
    relation: str = "view",
) -> ChannelScope:
    """FGA Check до existence, затем строка канала и tenant из неё.

    Нет доступа — 403 независимо от существования (authorization.mdc п. 2);
    Check пройден, а строки нет — 404.
    """
    obj = AuthzObject.sync_channel(channel_id)
    if relation == "edit":
        await authz.require_can_edit(obj, user_id=user_id)
    elif relation == "admin":
        await authz.require_can_admin(obj, user_id=user_id)
    else:
        await authz.require_can_view(obj, user_id=user_id)
    channel = await SyncChannel.get(channel_id)
    if channel is None:
        raise WsCommandError(
            "not_found", f"Channel {channel_id} not found.", error_code="not_found"
        )
    return ChannelScope(channel=channel, tenant_company_id=channel.company_id)


async def load_channel_row(channel_id: str) -> SyncChannel | None:
    """Загрузка канала БЕЗ FGA check — только где авторизация установлена иначе.

    Легальные вызовы: preview/join приглашения (доступ ещё не установлен
    по определению флоу) и tenant derive ПОСЛЕ авторизации, выполненной
    вне per-user FGA (send: гость звонка, speech-to-chat механизм).
    Все объектные операции с per-user доступом — только `require_channel_scope`.
    """
    return await SyncChannel.get(channel_id)
