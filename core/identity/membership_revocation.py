"""Отзыв членства между чтением пользователя и выбором компании.

Каждый запрос получает актуального пользователя из базы. Redis позволяет
отклонить и запрос, который успел прочитать членство до его удаления.
При повторном вступлении метка снимается.
"""
from __future__ import annotations

from core.clients.process_store import ProcessStore
from core.clients.redis_client import RedisClient
from core.logging import get_logger

logger = get_logger(__name__)

REVOCATION_KEY_PREFIX = "identity:membership_revoked:"

REVOCATION_TTL_SECONDS = 300


def _revocation_key(user_id: str, company_id: str) -> str:
    return f"{REVOCATION_KEY_PREFIX}{user_id}:{company_id}"


class MembershipRevocationRegistry:
    """Redis-реестр отозванных членств; клиент в конструкторе по канону DI."""

    def __init__(self, redis_client: RedisClient) -> None:
        self._redis: RedisClient = redis_client

    async def revoke(self, user_id: str, company_id: str) -> None:
        """Фиксирует отзыв для запросов, уже находящихся в обработке."""
        wrote = await self._redis.set(_revocation_key(user_id, company_id), "1", ttl=REVOCATION_TTL_SECONDS)
        if wrote is not True:
            # Roster/FGA остаются источником правды; overlay degradation не скрываем.
            logger.error(
                "identity.membership_revocation.revoke_degraded",
                user_id=user_id,
                company_id=company_id,
            )
            return
        logger.info(
            "identity.membership_revocation.revoked",
            user_id=user_id,
            company_id=company_id,
        )

    async def unrevoke(self, user_id: str, company_id: str) -> None:
        """Стирает факт отзыва при повторном добавлении членства."""
        _ = await self._redis.delete(_revocation_key(user_id, company_id))

    async def is_revoked(self, user_id: str, company_id: str) -> bool:
        """True, если членство отозвано и не восстановлено."""
        return bool(await self._redis.exists(_revocation_key(user_id, company_id)))


_registries: ProcessStore[MembershipRevocationRegistry] = ProcessStore(
    "MembershipRevocationRegistry"
)


def install_membership_revocation_registry(registry: MembershipRevocationRegistry) -> None:
    _registries.install(registry)


def reset_membership_revocation_registry() -> None:
    _registries.reset()


def get_membership_revocation_registry() -> MembershipRevocationRegistry:
    """Реестр отзыва членства, поставленный DI процесса; нет экземпляра — падение."""
    return _registries.require()
