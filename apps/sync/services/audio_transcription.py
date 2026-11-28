"""Лок STT голосового сообщения и язык STT процесса Sync.

Redis — клиент процесса. Ключ не переживает процесс: TTL берётся из
``transcribe_audio_redis_lock_ttl_seconds``. Клиент не закрывается.
"""

from uuid import uuid4

from core.clients.redis_client import RedisClient

_LOCK_RELEASE_LUA = """
if redis.call('get', KEYS[1]) == ARGV[1] then
  return redis.call('del', KEYS[1])
else
  return 0
end
"""


class SyncAudioTranscription:
    """Язык STT и эксклюзивный лок ``sync:transcribe_audio:{company_id}:{message_id}``."""

    def __init__(
        self,
        redis_client: RedisClient,
        lock_ttl_seconds: int,
        default_language: str,
    ) -> None:
        if lock_ttl_seconds <= 0:
            raise ValueError("transcribe_audio_redis_lock_ttl_seconds must be greater than 0.")
        language = default_language.strip()
        if language == "":
            raise ValueError("voice.stt.default_language is required.")
        self._redis: RedisClient = redis_client
        self.lock_ttl_seconds: int = lock_ttl_seconds
        self.default_language: str = language

    def lock_key(self, company_id: str, message_id: str) -> str:
        if company_id == "":
            raise ValueError("company_id is required.")
        if message_id == "":
            raise ValueError("message_id is required.")
        return f"sync:transcribe_audio:{company_id}:{message_id}"

    async def try_lock(self, company_id: str, message_id: str) -> str | None:
        """Токен лока, если ключа не было. Занятый ключ — None. Redis недоступен — ошибка клиента."""
        token = uuid4().hex
        acquired = await self._redis.set_nx(
            self.lock_key(company_id, message_id),
            token,
            self.lock_ttl_seconds,
        )
        if not acquired:
            return None
        return token

    async def release(self, company_id: str, message_id: str, token: str) -> None:
        """Снимает лок, только если значение ключа равно token."""
        if token == "":
            raise ValueError("token is required.")
        _ = await self._redis.eval(
            _LOCK_RELEASE_LUA,
            1,
            self.lock_key(company_id, message_id),
            token,
        )
