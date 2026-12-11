"""JWT процесса: сессионные токены и одноразовые инвайты.

Lifespan ставит оба сервиса из ``AuthConfig``. Инвайт пишет ``invite:used:{jti}``
в Redis клиента процесса.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

from core.clients.redis_client import RedisClient
from core.config.models import AuthConfig
from core.di.kit import recipe
from core.identity.membership_revocation import (
    MembershipRevocationRegistry,
    install_membership_revocation_registry,
    reset_membership_revocation_registry,
)
from core.utils.invite_tokens import (
    InviteTokenService,
    install_invite_token_service,
    reset_invite_token_service,
)
from core.utils.tokens import TokenService, install_token_service, reset_token_service


@recipe
async def bind_token_services(
    auth: AuthConfig,
    redis_client: RedisClient,
) -> AsyncIterator[None]:
    install_token_service(TokenService(auth))
    install_invite_token_service(InviteTokenService(auth, redis_client))
    try:
        yield
    finally:
        reset_invite_token_service()
        reset_token_service()

@recipe
async def bind_membership_revocation_registry(
    redis_client: RedisClient,
) -> AsyncIterator[None]:
    install_membership_revocation_registry(MembershipRevocationRegistry(redis_client))
    try:
        yield
    finally:
        reset_membership_revocation_registry()
