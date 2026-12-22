"""
Единая система токенов для платформы Linnex.
"""

from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import ClassVar

import jwt
from pydantic import BaseModel, Field

from core.clients.process_store import ProcessStore
from core.config.models import AuthConfig
from core.logging import get_logger
from core.realtime.channels import SESSION_JWT_ISSUER, session_jwt_channels, session_jwt_meta
from core.types import JsonObject, JsonValue, require_json_object
from core.utils.time import Instant, utcnow

logger = get_logger(__name__)


def jwt_claims_with_instants(decoded: JsonValue) -> dict[str, JsonValue | datetime]:
    """Translate verified JWT NumericDate seconds to the domain's UTC instants."""
    payload: dict[str, JsonValue | datetime] = dict(require_json_object(decoded, "jwt.payload"))
    for claim in ("exp", "iat"):
        value = payload.get(claim)
        if type(value) is int:
            try:
                payload[claim] = datetime.fromtimestamp(value, tz=timezone.utc)
            except (OverflowError, OSError) as exc:
                raise ValueError(f"Invalid JWT {claim}") from exc
    return payload


class TokenType(str, Enum):
    """Тип токена"""
    SESSION = "session"  # Обычный токен авторизации (7 дней)
    API = "api"          # Перманентный API токен (до 2 лет)
    EMBED_SESSION = "embed_session"  # Короткоживущий токен встраиваемого чата
    FLOW_UI_SHARE = "flow_ui_share"  # Scoped live-session viewer/collaborator
    CUSTOMER = "customer"  # Сессия покупателя витрины (customers.mdc)

class TokenData(BaseModel):
    """Данные токена"""

    user_id: str = Field(description="ID пользователя")
    company_id: str = Field(description="ID компании")
    roles: list[str] = Field(default_factory=list, description="Роли пользователя в компании")
    token_type: TokenType = Field(default=TokenType.SESSION, description="Тип токена")
    exp: Instant = Field(description="Время истечения")
    iat: Instant = Field(default_factory=utcnow, description="Время создания")
    session_id: str | None = Field(default=None, description="ID OAuth сессии (опционально)")
    email: str = Field(default="", description="Email пользователя")
    metadata: JsonObject = Field(default_factory=dict, description="Дополнительные данные")

class TokenService:
    """Единый сервис управления токенами"""

    SESSION_EXPIRES: ClassVar[int] = 86400 * 7           # 7 дней
    API_TOKEN_EXPIRES: ClassVar[int] = 86400 * 365 * 2   # 2 года
    EMBED_SESSION_EXPIRES: ClassVar[int] = 300           # 5 минут
    FLOW_UI_SHARE_EXPIRES: ClassVar[int] = 900           # 15 минут; grant остаётся revocable
    CUSTOMER_EXPIRES: ClassVar[int] = 86400 * 30         # 30 дней сессия покупателя

    def __init__(self, auth: AuthConfig) -> None:
        secret_key = auth.jwt_secret_key
        if not secret_key:
            raise ValueError('JWT secret key is not configured (auth.jwt_secret_key)')

        self.secret_key: str = secret_key
        self.algorithm: str = "HS256"

    def create_token(
        self,
        user_id: str,
        company_id: str = "",
        roles: list[str] | None = None,
        token_type: TokenType = TokenType.SESSION,
        expires_in: int | None = None,
        session_id: str | None = None,
        metadata: JsonObject | None = None,
        email: str = "",
    ) -> str:
        """
        Создает JWT токен.

        Аргументы:
            user_id: ID пользователя
            company_id: ID компании
            roles: Роли пользователя в компании
            token_type: Тип токена (SESSION или API)
            expires_in: Время жизни в секундах (по умолчанию зависит от типа)
            session_id: ID OAuth сессии (опционально)
            metadata: Дополнительные данные (provider, user_name и т.д.)
            email: Email пользователя

        Возвращает:
            JWT токен
        """
        if expires_in is None:
            if token_type == TokenType.API:
                expires_in = self.API_TOKEN_EXPIRES
            elif token_type == TokenType.EMBED_SESSION:
                expires_in = self.EMBED_SESSION_EXPIRES
            elif token_type == TokenType.FLOW_UI_SHARE:
                expires_in = self.FLOW_UI_SHARE_EXPIRES
            elif token_type == TokenType.CUSTOMER:
                expires_in = self.CUSTOMER_EXPIRES
            else:
                expires_in = self.SESSION_EXPIRES

        now = utcnow()
        expires_at = now + timedelta(seconds=expires_in)

        token_data = TokenData(
            user_id=user_id,
            company_id=company_id,
            roles=roles or [],
            token_type=token_type,
            iat=now,
            exp=expires_at,
            session_id=session_id,
            email=email,
            metadata=metadata or {},
        )

        payload = require_json_object(token_data.model_dump(mode="json"), "token.payload")
        payload['iat'] = int(now.timestamp())
        payload['exp'] = int(expires_at.timestamp())
        payload['token_type'] = token_data.token_type.value
        if token_type == TokenType.SESSION:
            payload["iss"] = SESSION_JWT_ISSUER
            payload["channels"] = session_jwt_channels(user_id, company_id)
            payload["meta"] = session_jwt_meta(company_id)
        elif token_type == TokenType.CUSTOMER:
            payload["iss"] = "platform.customer"

        token = jwt.encode(payload, self.secret_key, algorithm=self.algorithm)

        logger.info("auth.token.created", token_type=token_type.value, user_id=user_id, company_id=company_id)

        return token

    def create_api_token(
        self,
        user_id: str,
        company_id: str,
        roles: list[str] | None = None,
        expires_in: int = API_TOKEN_EXPIRES,
    ) -> str:
        """
        Создает долгоживущий API токен для интеграций.

        Аргументы:
            user_id: ID пользователя
            company_id: ID компании
            roles: Роли пользователя
            expires_in: Время жизни (по умолчанию 2 года)

        Возвращает:
            JWT токен
        """
        return self.create_token(
            user_id=user_id,
            company_id=company_id,
            roles=roles,
            token_type=TokenType.API,
            expires_in=expires_in,
        )

    def create_embed_session_token(
        self,
        *,
        user_id: str,
        company_id: str,
        roles: list[str] | None = None,
        expires_in: int = EMBED_SESSION_EXPIRES,
        metadata: JsonObject | None = None,
    ) -> str:
        """Создает короткоживущий токен для внешнего embed-чата."""
        return self.create_token(
            user_id=user_id,
            company_id=company_id,
            roles=roles,
            token_type=TokenType.EMBED_SESSION,
            expires_in=expires_in,
            metadata=metadata,
        )

    def create_customer_token(
        self,
        *,
        customer_id: str,
        phone_e164: str,
        scope_company_id: str,
        session_id: str,
        scope_company_ids: list[str] | None = None,
        expires_in: int = CUSTOMER_EXPIRES,
    ) -> str:
        """JWT покупателя витрины. `user_id=customer_id`; scope в metadata.

        `scope_company_ids` — все витрины, где покупатель подтверждал номер;
        `scope_company_id` — витрина последней верификации (primary).
        """
        scopes = list(scope_company_ids or [])
        if scope_company_id not in scopes:
            scopes.insert(0, scope_company_id)
        return self.create_token(
            user_id=customer_id,
            company_id=scope_company_id,
            roles=[],
            token_type=TokenType.CUSTOMER,
            expires_in=expires_in,
            session_id=session_id,
            metadata={
                "customer_id": customer_id,
                "phone_e164": phone_e164,
                "scope_company_id": scope_company_id,
                "scope_company_ids": scopes,
            },
        )

    def create_flow_ui_share_token(
        self,
        *,
        user_id: str,
        company_id: str,
        expires_in: int = FLOW_UI_SHARE_EXPIRES,
        metadata: JsonObject,
    ) -> str:
        """Mint a short-lived JWT whose authority is a revocable share grant."""
        return self.create_token(
            user_id=user_id,
            company_id=company_id,
            roles=["flow_ui_share"],
            token_type=TokenType.FLOW_UI_SHARE,
            expires_in=expires_in,
            metadata=metadata,
        )

    def validate_token(self, token: str) -> TokenData | None:
        """
        Проверяет JWT токен и возвращает данные.

        Аргументы:
            token: JWT токен для проверки

        Возвращает:
            Данные токена или None если недействителен
        """
        if not token:
            return None

        try:
            decoded_payload: JsonValue = jwt.decode(token, self.secret_key, algorithms=[self.algorithm])
        except jwt.ExpiredSignatureError:
            logger.warning("utils.jwt")
            return None
        except jwt.DecodeError as e:
            logger.warning("auth.token.invalid", error=str(e))
            return None
        except jwt.InvalidTokenError as e:
            logger.warning("auth.token.malformed", error=str(e))
            return None

        try:
            token_data = TokenData.model_validate(jwt_claims_with_instants(decoded_payload))
        except ValueError:
            logger.warning("auth.token.malformed")
            return None

        if token_data.exp < utcnow():
            logger.warning("utils.jwt")
            return None

        logger.debug("auth.token.valid", user_id=token_data.user_id, company_id=token_data.company_id)

        return token_data

_token_services: ProcessStore[TokenService] = ProcessStore("TokenService")


def install_token_service(service: TokenService) -> None:
    _token_services.install(service)


def reset_token_service() -> None:
    _token_services.reset()


def get_token_service() -> TokenService:
    """Сервис токенов, поставленный DI процесса."""
    return _token_services.require()
