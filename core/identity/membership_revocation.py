"""
Реестр отзыва членства в компании — мгновенная инвалидация доступа
revoked-member'а во всех процессах платформы.

Проблема: middleware кэширует проверку членства ``user.companies`` в
process-local TTL cache (30s). После ``remove_company_membership`` revoked
member сохраняет доступ к company-level операциям до истечения TTL в каждом
процессе. Object-level доступ при этом закрыт мгновенно — FGA tuples удаляются
в той же операции, а OpenFGA внешний и консистентный.

Решение: revocation-факт пишется в Redis при снятии членства и читается
resolver'ом при positive cache hit. Redis EXISTS — микросекунды, на порядок
дешевле Postgres-запроса, от которого кэш изначально защищал. Окно отзыва
схлопывается до нуля во всех процессах без event-bus инфраструктуры.

Повторное добавление членства стирает revocation-факт внутри окна. Истечение
ключа безопасно потому что roster остаётся источником правды, а positive cache
entries имеют строго меньший TTL; re-add внутри окна не блокируется устаревшим фактом.
"""
from __future__ import annotations

from core.clients.process_store import ProcessStore
from core.clients.redis_client import RedisClient
from core.logging import get_logger

logger = get_logger(__name__)

REVOCATION_KEY_PREFIX = "identity:membership_revoked:"

# Реестр не является ledger отзыва: roster ``user.companies`` и FGA tuples
# остаются источниками правды. Ключ нужен только чтобы перекрыть positive
# process-local membership-cache записи, чей TTL ограничен resolver'ом (30s).
# 300s — десятикратный запас над этим окном; после истечения stale positive
# cache entry уже не может существовать при текущей топологии.
REVOCATION_TTL_SECONDS = 300


def _revocation_key(user_id: str, company_id: str) -> str:
    return f"{REVOCATION_KEY_PREFIX}{user_id}:{company_id}"


class MembershipRevocationRegistry:
    """Redis-реестр отозванных членств; клиент в конструкторе по канону DI."""

    def __init__(self, redis_client: RedisClient) -> None:
        self._redis: RedisClient = redis_client

    async def revoke(self, user_id: str, company_id: str) -> None:
        """Фиксирует отзыв членства на окно, перекрывающее positive cache staleness."""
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
