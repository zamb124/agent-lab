"""Каналы push процесса.

Канал есть только когда у процесса есть его учётные данные. Пустые ключи
не создают сервис. Отсутствие установки — ошибка старта, а не «push выключен».
"""

from __future__ import annotations

from dataclasses import dataclass

import httpx2

from core.clients.process_store import ProcessStore
from core.config import BaseSettings
from core.config.models import PushConfig
from core.push.apns_credentials import ResolvedApnsCredentials, resolve_apns_credentials
from core.push.apns_service import ApnsPushService
from core.push.fcm_credentials import ResolvedFcmCredentials, resolve_fcm_credentials
from core.push.fcm_service import FcmPushService
from core.push.models import PushSubscription
from core.push.products import ProductCatalog, product_catalog
from core.push.service import WebPushService


@dataclass(slots=True)
class NativeChannels:
    apns_push: ApnsPushService | None
    fcm_push: FcmPushService | None

    async def aclose(self) -> None:
        if self.apns_push is not None:
            await self.apns_push.aclose()
        if self.fcm_push is not None:
            await self.fcm_push.aclose()


class PushChannels:
    def __init__(
        self,
        *,
        web_push: WebPushService | None,
        apns_push: ApnsPushService | None,
        fcm_push: FcmPushService | None,
        catalog: ProductCatalog | None = None,
        legacy_product: str | None = None,
        providers: dict[str, NativeChannels] | None = None,
    ) -> None:
        self.web_push: WebPushService | None = web_push
        self.catalog: ProductCatalog | None = catalog
        self.legacy_product: str | None = legacy_product
        self.providers: dict[str, NativeChannels] = dict(providers or {})
        self.providers["default"] = NativeChannels(apns_push, fcm_push)

    def channel_for(self, sub: PushSubscription) -> WebPushService | ApnsPushService | FcmPushService | None:
        scheme = sub.endpoint.partition(":")[0]
        if scheme == "https":
            return self.web_push
        if scheme not in {"fcm", "apns"}:
            return None
        name = "default"
        if self.catalog is not None:
            app_id = sub.keys.get("app_id")
            product = self.catalog.product(scheme, app_id) if app_id else self.legacy_product
            if product is None:
                return None
            name = self.catalog.products[product].push.provider
        provider = self.providers[name]
        return provider.apns_push if scheme == "apns" else provider.fcm_push

    async def aclose(self) -> None:
        for provider in self.providers.values():
            await provider.aclose()

    def any_configured(self) -> bool:
        return self.web_push is not None or any(
            provider.apns_push is not None or provider.fcm_push is not None
            for provider in self.providers.values()
        )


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
    credentials: ResolvedApnsCredentials | None, topics: tuple[str, ...] = (),
) -> ApnsPushService | None:
    if credentials is None:
        return None
    return ApnsPushService(
        team_id=credentials.team_id,
        key_id=credentials.key_id,
        private_key_pem=credentials.private_key_pem,
        bundle_id=credentials.bundle_id,
        use_sandbox=credentials.use_sandbox,
        additional_bundle_ids=topics,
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
        client_factory=lambda: httpx2.AsyncClient(timeout=30.0),
    )


def build_push_channels(
    settings: BaseSettings, catalog: ProductCatalog | None = None,
) -> PushChannels:
    catalog = catalog or product_catalog()
    topics: dict[str, list[str]] = {}
    for product in catalog.products.values():
        topics.setdefault(product.push.provider, []).append(product.ios)
    providers: dict[str, NativeChannels] = {}
    for name, ids in topics.items():
        if name == "default":
            continue
        profile = settings.push.native_providers.get(name)
        if profile is None:
            raise ValueError(f"Missing push.native_providers.{name}")
        # Обособленная команда Apple никогда не наследует ключ Sign in with Apple.
        credentials = None
        if profile.apns_team_id and profile.apns_key_id and profile.apns_private_key:
            credentials = ResolvedApnsCredentials(
                team_id=profile.apns_team_id, key_id=profile.apns_key_id,
                private_key_pem=profile.apns_private_key, bundle_id=ids[0],
                use_sandbox=profile.apns_use_sandbox,
            )
        providers[name] = NativeChannels(
            apns_push=apns_push_from_credentials(credentials, tuple(ids)),
            fcm_push=fcm_push_from_credentials(resolve_fcm_credentials(profile)),
        )
    return PushChannels(
        web_push=web_push_from_config(settings.push),
        apns_push=apns_push_from_credentials(
            resolve_apns_credentials(settings), tuple(topics.get("default", [])),
        ),
        fcm_push=fcm_push_from_credentials(resolve_fcm_credentials(settings.push)),
        catalog=catalog,
        legacy_product=catalog.product("apns", settings.push.apns_bundle_id or ""),
        providers=providers,
    )


def install_push_channels(channels: PushChannels) -> None:
    _push_channels.install(channels)


def reset_push_channels() -> None:
    _push_channels.reset()


def get_push_channels() -> PushChannels:
    return _push_channels.require()
