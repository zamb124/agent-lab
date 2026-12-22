"""
Одноразовые инвайт-токены для приглашения пользователей в компанию.

Отдельный тип JWT (typ="invite") — не смешивать с сессионным TokenData.
Одноразовость обеспечивается Redis SET NX по jti.
"""

import uuid
from datetime import timedelta

import jwt
from pydantic import BaseModel, Field

from core.clients.process_store import ProcessStore
from core.clients.redis_client import RedisClient
from core.config.models import AuthConfig
from core.logging import get_logger
from core.utils.time import Instant, utcnow
from core.utils.tokens import jwt_claims_with_instants

logger = get_logger(__name__)
INVITE_TOKEN_TYPE = "invite"
INVITE_TOKEN_AUDIENCE = "invite"
INVITE_EXPIRES_SECONDS = 60 * 60 * 24 * 7  # 7 дней
INVITE_REDIS_KEY_PREFIX = "invite:used:"


class InviteTokenData(BaseModel):
    """Данные инвайт-токена"""

    company_id: str = Field(description="ID компании")
    role: str = Field(description="Роль приглашённого в компании")
    invited_by: str = Field(description="user_id инициатора приглашения")
    jti: str = Field(description="Уникальный ID токена (для одноразовости)")
    exp: Instant = Field(description="Время истечения")
    iat: Instant = Field(description="Время создания")
    typ: str = Field(default=INVITE_TOKEN_TYPE)
    aud: str = Field(default=INVITE_TOKEN_AUDIENCE)

class InviteTokenService:
    """Сервис создания и проверки инвайт-токенов"""

    def __init__(self, auth: AuthConfig, redis_client: RedisClient) -> None:
        secret = auth.jwt_secret_key
        if not secret:
            raise ValueError('JWT secret key is not configured (auth.jwt_secret_key)')
        self._secret: str = secret
        self._algorithm: str = "HS256"
        self._redis: RedisClient = redis_client

    def create(self, company_id: str, role: str, *, invited_by: str) -> tuple[str, str]:
        """
        Создаёт одноразовый инвайт-токен.

        Возвращает:
            (jwt_string, jti) — строка токена и его уникальный ID
        """
        if invited_by == "":
            raise ValueError("invited_by must be non-empty string")

        now = utcnow()
        expires_at = now + timedelta(seconds=INVITE_EXPIRES_SECONDS)
        jti = str(uuid.uuid4())

        payload = {
            "typ": INVITE_TOKEN_TYPE,
            "aud": INVITE_TOKEN_AUDIENCE,
            "company_id": company_id,
            "role": role,
            "invited_by": invited_by,
            "jti": jti,
            "iat": int(now.timestamp()),
            "exp": int(expires_at.timestamp()),
        }

        token = jwt.encode(payload, self._secret, algorithm=self._algorithm)
        logger.info(
            "invite.token_created",
            jti=jti,
            company_id=company_id,
            role=role,
            invited_by=invited_by,
        )
        return token, jti

    def validate(self, token: str) -> InviteTokenData:
        """
        Проверяет подпись и содержимое инвайт-токена.

        Исключения:
            jwt.ExpiredSignatureError: токен истёк
            jwt.InvalidTokenError: неверная подпись или формат
            ValueError: неверный typ/aud или нет invited_by
        """
        payload = jwt.decode(
            token,
            self._secret,
            algorithms=[self._algorithm],
            audience=INVITE_TOKEN_AUDIENCE,
        )
        data = InviteTokenData.model_validate(jwt_claims_with_instants(payload))

        if data.typ != INVITE_TOKEN_TYPE:
            raise ValueError(f"Invalid token type: {data.typ!r}")

        if data.invited_by == "":
            raise ValueError('Invite token without invited_by')

        return data

    async def burn(self, jti: str, ttl_seconds: int) -> bool:
        """
        Атомарно «сжигает» инвайт-токен в Redis (SET NX).

        Возвращает:
            True — токен успешно записан (ещё не использовался)
            False — токен уже был использован ранее
        """
        key = f"{INVITE_REDIS_KEY_PREFIX}{jti}"
        return await self._redis.set_nx(key, "1", ttl_seconds)

    async def jti_already_used(self, jti: str) -> bool:
        """True, если jti отмечен использованным в Redis (одноразовый инвайт израсходован)."""
        key = f"{INVITE_REDIS_KEY_PREFIX}{jti}"
        val = await self._redis.get(key)
        return val is not None


_invite_token_services: ProcessStore[InviteTokenService] = ProcessStore("InviteTokenService")


def install_invite_token_service(service: InviteTokenService) -> None:
    _invite_token_services.install(service)


def reset_invite_token_service() -> None:
    _invite_token_services.reset()


def get_invite_token_service() -> InviteTokenService:
    """Сервис инвайт-токенов, поставленный DI процесса."""
    return _invite_token_services.require()
