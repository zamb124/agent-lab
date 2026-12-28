"""VK ID для входа пользователя платформы через OAuth 2.1 с PKCE."""

import base64
import hashlib
from typing import override
from urllib.parse import urlencode

from core.config.models import AuthProviderConfig
from core.http import request_public_oauth
from core.identity.base_provider import BaseAuthProvider
from core.models.identity_models import AuthProvider, ProviderUserInfo
from core.types import JsonObject, parse_json_object, require_json_object


class VkProvider(BaseAuthProvider):
    def __init__(self, config: AuthProviderConfig):
        super().__init__(AuthProvider.VK, config)

    @override
    def validate_config(self) -> bool:
        # VK ID использует публичный идентификатор приложения и одноразовый verifier.
        return bool(
            self.config.enabled and self.client_id and self.client_id.isdecimal()
            and self.auth_url and self.token_url and self.userinfo_url
        )

    async def _post_form(
        self, url: str, data: dict[str, str]
    ) -> JsonObject:
        response = await request_public_oauth("POST", url, data=data, timeout=20)
        if response.status_code != 200:
            raise ValueError(f"{self.provider_name.value} returned an error: {response.status_code}")
        result = parse_json_object(response.content, f"{self.provider_name.value}.response")
        if "error" in result:
            raise ValueError(f"{self.provider_name.value} rejected the request")
        return result

    @staticmethod
    def _access_token(token: JsonObject) -> str:
        value = token.get("access_token")
        if not isinstance(value, str) or not value.strip():
            raise ValueError("OAuth access_token missing")
        return value

    @override
    def get_authorization_url(
        self, state: str, redirect_uri: str, *, code_verifier: str | None = None
    ) -> str:
        if not code_verifier:
            raise ValueError("VK code_verifier required")
        params = self._build_auth_params(state, redirect_uri)
        digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
        params["code_challenge"] = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
        params["code_challenge_method"] = "S256"
        return f"{self.auth_url}?{urlencode(params)}"

    @override
    async def exchange_code_for_token(
        self, code: str, redirect_uri: str, *, code_verifier: str | None = None,
        device_id: str | None = None, state: str | None = None,
    ) -> tuple[str, str | None]:
        if not self.client_id or not code_verifier or not device_id or not state:
            raise ValueError("Incomplete VK login")
        token = await self._post_form(self.token_url, {
            "grant_type": "authorization_code",
            "client_id": self.client_id,
            "redirect_uri": redirect_uri,
            "code": code,
            "code_verifier": code_verifier,
            "device_id": device_id,
            "state": state,
        })
        if token.get("state") != state:
            raise ValueError("Invalid VK state")
        return self._access_token(token), None

    @override
    async def get_user_info(
        self, access_token: str, first_login_user_json: str | None = None
    ) -> ProviderUserInfo:
        if not self.client_id:
            raise ValueError("VK client_id required")
        profile = await self._post_form(
            self.userinfo_url, {"client_id": self.client_id, "access_token": access_token}
        )
        user = require_json_object(profile.get("user"), "vk.user")
        subject = user.get("user_id")
        if not isinstance(subject, (str, int)) or isinstance(subject, bool) or not str(subject).strip():
            raise ValueError("Invalid VK user_id")
        parts = (user.get("first_name"), user.get("last_name"))
        name = " ".join(part.strip() for part in parts if isinstance(part, str) and part.strip())
        if not name:
            raise ValueError("Invalid VK name")
        return ProviderUserInfo(provider_user_id=str(subject), name=name, email="")
