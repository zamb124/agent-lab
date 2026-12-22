"""Фикстура жизненного цикла эмулятора провайдеров верификации телефона.

Поднимает реальный Granian на свободном порту и прописывает бренд-конфиг
`customer_auth.brands["linnex.io"]` с endpoint'ами на эмулятор — ни одного
monkeypatch: прод-код читает URL из конфига, как в проде.

Host-заголовок `linnex.io` резолвится в apex `linnex.io`; cookie
`customer_token` ставится на `.linnex.io` — не public suffix, jar её
принимает (в отличие от `localhost`/`lvh.me`, которые в PSL).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass

import pytest

from apps.shop.di import ShopDi
from core.config.models import (
    CustomerAuthBrandConfig,
    CustomerAuthMaxBotConfig,
    CustomerAuthOAuthClientConfig,
    CustomerAuthSmsruConfig,
    CustomerAuthTelegramBotConfig,
)
from tests.fixtures.emulators import EmulatorServer
from tests.fixtures.phone_verification_emulator.app import (
    create_phone_verification_emulator_app,
)
from tests.fixtures.phone_verification_emulator.store import ProviderEmulatorStore

EMULATOR_APEX = "linnex.io"
TG_BOT_TOKEN = "111111:emu-telegram-token"
TG_BOT_USERNAME = "linnex_emulator_bot"
TG_WEBHOOK_SECRET = "emu-tg-secret"
MAX_ACCESS_TOKEN = "emu-max-access-token"
MAX_BOT_NAME = "linnex_emu_bot"
MAX_WEBHOOK_SECRET = "emu-max-secret"
OAUTH_CLIENT_ID = "emu-client-id"
OAUTH_CLIENT_SECRET = "emu-client-secret"
SMSRU_API_ID = "emu-smsru-api-id"


@dataclass(frozen=True)
class PhoneVerificationEmulatorHandle:
    base_url: str
    apex: str
    store: ProviderEmulatorStore


def emulator_brand_config(base_url: str) -> CustomerAuthBrandConfig:
    oauth = {
        slug: CustomerAuthOAuthClientConfig(
            enabled=True,
            client_id=OAUTH_CLIENT_ID,
            client_secret=OAUTH_CLIENT_SECRET,
            authorize_url=authorize_url,
            token_url=token_url,
            userinfo_url=userinfo_url,
        )
        for slug, authorize_url, token_url, userinfo_url in [
            (
                "yandex",
                f"{base_url}/yandex/authorize",
                f"{base_url}/yandex/token",
                f"{base_url}/yandex/info",
            ),
            (
                "vk",
                f"{base_url}/vk/authorize",
                f"{base_url}/vk/oauth2/auth",
                f"{base_url}/vk/oauth2/user_info",
            ),
            (
                "sber",
                f"{base_url}/sber/CSAFront/oidc/authorize.do",
                f"{base_url}/sber/ru/prod/tokens/v2/oidc",
                f"{base_url}/sber/ru/prod/sberbankid/v2.1/userinfo",
            ),
        ]
    }
    return CustomerAuthBrandConfig(
        telegram=CustomerAuthTelegramBotConfig(
            enabled=True,
            bot_token=TG_BOT_TOKEN,
            bot_username=TG_BOT_USERNAME,
            webhook_secret=TG_WEBHOOK_SECRET,
            api_base_url=f"{base_url}/tg",
            polling_enabled=True,
        ),
        max=CustomerAuthMaxBotConfig(
            enabled=True,
            access_token=MAX_ACCESS_TOKEN,
            bot_name=MAX_BOT_NAME,
            webhook_secret=MAX_WEBHOOK_SECRET,
            api_base_url=f"{base_url}/max",
        ),
        yandex=oauth["yandex"],
        vk=oauth["vk"],
        sber=oauth["sber"],
        smsru=CustomerAuthSmsruConfig(
            enabled=True,
            api_id=SMSRU_API_ID,
            api_base_url=f"{base_url}/smsru",
        ),
    )


@pytest.fixture
async def phone_verification_emulator(
    emulator_server: EmulatorServer, shop_di: ShopDi,
) -> AsyncIterator[PhoneVerificationEmulatorHandle]:
    store = ProviderEmulatorStore(
        max_access_token=MAX_ACCESS_TOKEN,
        client_credentials={
            "yandex": (OAUTH_CLIENT_ID, OAUTH_CLIENT_SECRET),
            "vk": (OAUTH_CLIENT_ID, OAUTH_CLIENT_SECRET),
            "sber": (OAUTH_CLIENT_ID, OAUTH_CLIENT_SECRET),
        },
    )
    app = create_phone_verification_emulator_app(store)
    with emulator_server.serve(app) as base_url:
        brands = shop_di.settings.customer_auth.brands
        previous = brands.get(EMULATOR_APEX)
        brands[EMULATOR_APEX] = emulator_brand_config(base_url)
        try:
            yield PhoneVerificationEmulatorHandle(
                base_url=base_url, apex=EMULATOR_APEX, store=store
            )
        finally:
            if previous is not None:
                brands[EMULATOR_APEX] = previous
            else:
                brands.pop(EMULATOR_APEX, None)
