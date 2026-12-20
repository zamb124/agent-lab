"""Presence: онлайн через Centrifugo HTTP API bus; last_seen — Redis."""

from __future__ import annotations

from dataclasses import dataclass

from core.clients.redis_client import RedisClient
from core.realtime.presence import fetch_users_presence
from core.utils.time import InstantText, format_instant, utcnow_iso

SYNC_LAST_SEEN_PREFIX = "sync:last_seen:"
SYNC_LAST_SEEN_TTL_SEC = 365 * 24 * 3600


def sync_last_seen_key(user_id: str) -> str:
    return f"{SYNC_LAST_SEEN_PREFIX}{user_id}"


@dataclass(frozen=True, slots=True)
class PeerPresenceRow:
    """Снимок присутствия одного пользователя для API /company/members."""

    user_id: str
    is_online: bool
    last_seen_at: InstantText | None


class SyncPresenceService:
    """Онлайн — Centrifugo presence; last_seen — Redis процесса, если офлайн."""

    def __init__(self, redis_client: RedisClient) -> None:
        self._redis: RedisClient = redis_client

    async def peer_presence(self, user_ids: list[str]) -> dict[str, PeerPresenceRow]:
        if not user_ids:
            return {}
        batch = await fetch_users_presence(user_ids)
        by_id = {item.user_id: item for item in batch.items}
        out: dict[str, PeerPresenceRow] = {}
        for user_id in user_ids:
            snapshot = by_id.get(user_id)
            if snapshot is None:
                raise RuntimeError(f"presence batch missing user_id {user_id}")
            if snapshot.connected:
                _ = await self._redis.set(
                    sync_last_seen_key(user_id),
                    utcnow_iso(),
                    ttl=SYNC_LAST_SEEN_TTL_SEC,
                )
                out[user_id] = PeerPresenceRow(user_id=user_id, is_online=True, last_seen_at=None)
                continue
            raw_last_seen = await self._redis.get(sync_last_seen_key(user_id))
            out[user_id] = PeerPresenceRow(
                user_id=user_id,
                is_online=False,
                last_seen_at=format_instant(raw_last_seen) if raw_last_seen is not None else None,
            )
        return out
