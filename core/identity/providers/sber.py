"""Вход через Сбер ID. Ответ с ID Token принимается только от token endpoint по mTLS."""

import base64
import hashlib
import secrets
import ssl
import uuid
from datetime import datetime
from tempfile import NamedTemporaryFile
from typing import NamedTuple, override
from urllib.parse import urlencode, urlsplit

import httpx2
import jwt
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives.serialization import (
    BestAvailableEncryption,
    Encoding,
    PrivateFormat,
    pkcs12,
)

from core.clients.payment.tinkoff_ssl import russian_trusted_root_ca_pem, russian_trusted_sub_ca_pem
from core.config.base import PLATFORM_DEFAULT_APEX
from core.config.models import AuthProviderConfig
from core.http import ProxyStrategy, get_httpx_client
from core.identity.base_provider import BaseAuthProvider
from core.logging import get_logger
from core.models.identity_models import AuthProvider, ProviderUserInfo
from core.types import JsonObject, parse_json_object, require_json_object
from core.utils.time import utcnow

logger = get_logger(__name__)
CALLBACK = f"https://{PLATFORM_DEFAULT_APEX}/auth/callback/sber"


class SberGrant(NamedTuple):
    access_token: str
    subject: str


def _client_tls(bundle: str, password: str) -> tuple[ssl.SSLContext, datetime]:
    key, cert, chain = pkcs12.load_key_and_certificates(
        base64.b64decode(bundle, validate=True), password.encode()
    )
    if not key or not cert or not cert.not_valid_before_utc <= utcnow() < cert.not_valid_after_utc:
        raise ValueError("Invalid Sber ID certificate")
    context = ssl.create_default_context()
    context.load_verify_locations(cadata=russian_trusted_root_ca_pem())
    context.load_verify_locations(cadata=russian_trusted_sub_ca_pem())
    # Сбер передаёт доверенную цепочку SberAPI CA в контейнере PKCS#12.
    if chain:
        context.load_verify_locations(
            cadata="".join(c.public_bytes(Encoding.PEM).decode() for c in chain)
        )
    # SSLContext принимает имя файла. Временный файл имеет права 0600, ключ зашифрован.
    ephemeral = secrets.token_hex(32).encode()
    with NamedTemporaryFile() as pem:
        _ = pem.write(cert.public_bytes(Encoding.PEM))
        for issuer in chain or ():
            if issuer.issuer != issuer.subject:
                _ = pem.write(issuer.public_bytes(Encoding.PEM))
        _ = pem.write(
            key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, BestAvailableEncryption(ephemeral))
        )
        pem.flush()
        context.load_cert_chain(pem.name, password=ephemeral)
    return context, cert.not_valid_after_utc


def _field(data: JsonObject, name: str) -> str:
    value = data.get(name)
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise ValueError("Missing Sber ID field")
    return value


class SberProvider(BaseAuthProvider):
    def __init__(self, config: AuthProviderConfig):
        super().__init__(AuthProvider.SBER, config)
        self._tls: ssl.SSLContext | None = None
        self._expires: datetime | None = None

    @override
    def validate_config(self) -> bool:
        self._tls = self._expires = None
        bundle, password = self.config.sber_p12_base64, self.config.sber_p12_password
        if not (bundle and password and super().validate_config()):
            return False
        try:
            token, profile = urlsplit(self.token_url), urlsplit(self.userinfo_url)
            auth = urlsplit(self.auth_url)
        except ValueError:
            return False
        if (
            not self.client_id
            or not self.client_secret
            or self.client_id.startswith("YOUR_")
            or self.client_secret.startswith("YOUR_")
            or self.client_id.strip() != self.client_id
            or self.client_secret.strip() != self.client_secret
            or self.scope != "openid"
            or token.scheme != "https"
            or not token.hostname
            or profile.scheme != "https"
            or token.netloc != profile.netloc
            or token.username is not None
            or auth.scheme != "https"
            or auth.netloc != "id.sber.ru"
            or auth.query
            or auth.fragment
        ):
            return False
        try:
            self._tls, self._expires = _client_tls(bundle, password)
        except ValueError, TypeError, OSError, UnsupportedAlgorithm:
            logger.warning("auth.sber.invalid_certificate")
            return False
        return True

    def available(self) -> bool:
        return self._tls is not None and self._expires is not None and utcnow() < self._expires

    @override
    def get_authorization_url(
        self,
        state: str,
        redirect_uri: str,
        *,
        nonce: str | None = None,
        code_verifier: str | None = None,
    ) -> str:
        if redirect_uri != CALLBACK or not nonce or not code_verifier or not self.available():
            raise ValueError("Invalid Sber ID login")
        params = self._build_auth_params(state, redirect_uri)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(code_verifier.encode("ascii")).digest())
        params.update(
            client_type="PRIVATE",
            app="false",
            nonce=nonce,
            code_challenge_method="S256",
            code_challenge=challenge.rstrip(b"=").decode("ascii"),
        )
        return f"{self.auth_url}?{urlencode(params)}"

    async def _request(
        self,
        url: str,
        headers: dict[str, str],
        data: dict[str, str] | None = None,
        *,
        completed: bool = False,
    ) -> JsonObject:
        if not self._tls or not self.available():
            raise ValueError("Sber ID unavailable")
        try:
            async with get_httpx_client(
                timeout=4 if completed else 12,
                strategy=ProxyStrategy.DIRECT_ONLY,
                verify=self._tls,
                follow_redirects=False,
            ) as client:
                response = await client.request(
                    "GET" if data is None else "POST", url, headers=headers, data=data
                )
            if not response.is_success:
                logger.warning("auth.sber.http_error", status=response.status_code)
                raise ValueError("Sber ID rejected request")
            if completed:
                return {}
            result = parse_json_object(response.content, "sber.response")
            if "error" in result:
                raise ValueError("Sber ID rejected request")
            return result
        except (httpx2.HTTPError, OSError, TypeError, ValueError) as exc:
            logger.warning("auth.sber.request_failed", reason=type(exc).__name__)
            raise ValueError("Sber ID request failed") from None

    @override
    async def exchange_code_for_token(
        self,
        code: str,
        redirect_uri: str,
        *,
        nonce: str | None = None,
        code_verifier: str | None = None,
    ) -> SberGrant:
        if not self.client_id or not nonce or not code_verifier or redirect_uri != CALLBACK:
            raise ValueError("Incomplete Sber ID login")
        data = self._build_token_data(code, redirect_uri)
        data["code_verifier"] = code_verifier
        token = await self._request(
            self.token_url, {"RqUID": uuid.uuid4().hex, "Accept": "application/json"}, data
        )
        # Сбер возвращает в том числе alg=none. Источник удостоверяет mTLS (OIDC Core §3.1.3.7).
        # Не принимаем ID Token из браузера. Сверяем sub с независимым ответом UserInfo.
        try:
            claims = require_json_object(
                jwt.decode(
                    _field(token, "id_token"),
                    audience=self.client_id,
                    issuer="id.sber.ru",
                    options={
                        "verify_signature": False,
                        "verify_aud": True,
                        "verify_iss": True,
                        "verify_exp": True,
                        "verify_iat": True,
                        "verify_nbf": True,
                        "require": ["sub", "exp", "iat", "aud", "iss", "nonce"],
                    },
                ),
                "sber.id_token",
            )
        except (jwt.PyJWTError, TypeError, OverflowError) as exc:
            raise ValueError("Invalid Sber ID token") from exc
        if claims.get("aud") != self.client_id or not secrets.compare_digest(
            _field(claims, "nonce").encode(), nonce.encode()
        ):
            raise ValueError("Sber ID challenge mismatch")
        return SberGrant(_field(token, "access_token"), _field(claims, "sub"))

    @override
    async def get_user_info(
        self,
        access_token: str,
        first_login_user_json: str | None = None,
        *,
        subject: str | None = None,
    ) -> ProviderUserInfo:
        if not subject or len(subject) > 200:
            raise ValueError("Invalid Sber ID subject")
        profile = await self._request(
            self.userinfo_url,
            {
                "Authorization": f"Bearer {access_token}",
                "x-introspect-rquid": uuid.uuid4().hex,
            },
        )
        if _field(profile, "sub") != subject:
            raise ValueError("Sber ID subject mismatch")
        return ProviderUserInfo(provider_user_id=subject, name="Сбер ID", email="")

    async def confirm_login(self, access_token: str) -> None:
        # В сбое уведомления Сбера нет оснований отказывать в уже подтверждённом входе.
        try:
            _ = await self._request(
                f"https://{urlsplit(self.token_url).netloc}/api/v2/auth/completed",
                {
                    "Authorization": f"Bearer {access_token}",
                    "RqUID": uuid.uuid4().hex,
                },
                completed=True,
            )
        except ValueError:
            logger.warning("auth.sber.confirmation_failed")
