"""Каналы офлайн-push процесса.

Канал есть только когда у процесса есть его учётные данные. Пустые ключи
не создают сервис. Отсутствие установки — ошибка старта, а не «push выключен».
"""

from __future__ import annotations

from core.clients.process_store import ProcessStore
from core.config import BaseSettings
from core.config.models import PushConfig
from core.push.apns_credentials import ResolvedApnsCredentials, resolve_apns_credentials
from core.push.apns_service import ApnsPushService
from core.push.fcm_credentials import ResolvedFcmCredentials, resolve_fcm_credentials
from core.push.fcm_service import FcmPushService
from core.push.service import WebPushService


class PushChannels:
    def __init__(
        self,
        *,
        web_push: WebPushService | None,
        apns_push: ApnsPushService | None,
        fcm_push: FcmPushService | None,
    ) -> None:
        self.web_push: WebPushService | None = web_push
        self.apns_push: ApnsPushService | None = apns_push
        self.fcm_push: FcmPushService | None = fcm_push

    def any_configured(self) -> bool:
        return self.web_push is not None or self.apns_push is not None or self.fcm_push is not None


_push_channels: ProcessStore[PushChannels] = ProcessStore("PushChannels")


def web_push_from_config(push: PushConfig) -> WebPushService | None:
    if not push.enabled:
        return None
    private_key = push.vapid_private_key
    public_key = push.vapid_public_key
    if (
        private_key is None
        or public_key is None
        or private_key.strip() == ""
        or public_key.strip() == ""
    ):
        raise ValueError(
            "push.enabled=true requires push.vapid_private_key and push.vapid_public_key"
        )
    return WebPushService(
        vapid_private_key=private_key,
        vapid_public_key=public_key,
        vapid_email=push.vapid_email,
    )


def apns_push_from_credentials(
    credentials: ResolvedApnsCredentials | None,
) -> ApnsPushService | None:
    if credentials is None:
        return None
    return ApnsPushService(
        team_id=credentials.team_id,
        key_id=credentials.key_id,
        private_key_pem=credentials.private_key_pem,
        bundle_id=credentials.bundle_id,
        use_sandbox=credentials.use_sandbox,
    )


def fcm_push_from_credentials(
    credentials: ResolvedFcmCredentials | None,
) -> FcmPushService | None:
    if credentials is None:
        return None
    return FcmPushService(
        project_id=credentials.project_id,
        client_email=credentials.client_email,
        private_key_pem=credentials.private_key_pem,
        token_uri=credentials.token_uri,
    )


def build_push_channels(settings: BaseSettings) -> PushChannels:
    return PushChannels(
        web_push=web_push_from_config(settings.push),
        apns_push=apns_push_from_credentials(resolve_apns_credentials(settings)),
        fcm_push=fcm_push_from_credentials(resolve_fcm_credentials(settings.push)),
    )


def install_push_channels(channels: PushChannels) -> None:
    _push_channels.install(channels)


def reset_push_channels() -> None:
    _push_channels.reset()


def get_push_channels() -> PushChannels:
    return _push_channels.require()
