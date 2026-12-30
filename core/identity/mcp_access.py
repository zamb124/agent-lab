"""Делегирование внешнему клиенту. Секреты и коды в ключах Redis только в виде хеша."""

import hashlib
import re
import secrets
from datetime import timedelta
from typing import Self
from urllib.parse import urlencode, urlsplit

from pydantic import Field, model_validator

from core.clients.flows_models import ASSISTANT_LIMIT, AssistantBinding
from core.clients.redis_client import RedisClient
from core.errors.boundary import PlatformAccessDeniedError
from core.identity.legal_access import current_workspace
from core.identity.mcp_clients import HOSTED, OAUTH_PATH, RESOURCE_PATH, SERVER_DOCUMENTS
from core.identity.pkce import verify_pkce_s256
from core.logging import get_logger
from core.models.base import StrictBaseModel
from core.types import JsonObject
from core.utils.time import Instant, utcnow
from core.utils.tokens import TokenData, TokenType

PROTECTED_ROOT = "/.well-known/oauth-protected-resource"
PROTECTED_METADATA = PROTECTED_ROOT + RESOURCE_PATH
AUTHORIZATION_METADATA = "/.well-known/oauth-authorization-server"
DISCOVERY_PATHS = (PROTECTED_ROOT, PROTECTED_METADATA, AUTHORIZATION_METADATA, *SERVER_DOCUMENTS)
SCOPE = "mcp:read"
PROPOSE_SCOPE = "mcp:propose"
SCOPES = SCOPE + " " + PROPOSE_SCOPE
ACCESS_PREFIX = "mca_"
_GRANT_TTL = 30 * 86400
_ACCESS_TTL = 600
_REQUESTS_PER_MINUTE = 240
logger = get_logger(__name__)


REVIEW_PATH = OAUTH_PATH + "/review/"


def review_path(proposal: str, namespace: str) -> str:
    return REVIEW_PATH + proposal + "?" + urlencode({"namespace": namespace})


def grant_reference(handle: str) -> str:
    """Correlation only. Never log the actual credentials or disconnect handle."""
    return hashlib.sha256(handle.encode()).hexdigest()[:24]


def _key(kind: str, value: str) -> str:
    return "mcp:oauth:" + kind + ":" + hashlib.sha256(value.encode()).hexdigest()


def grant_key(handle: str) -> str:
    return _key("grant", handle)


class RegisteredClient(StrictBaseModel):
    issuer: str
    name: str
    redirects: list[str]

    @model_validator(mode="after")
    def validate_redirects(self) -> Self:
        if not 1 <= len(self.redirects) <= 8 or not 1 <= len(self.name) <= 96:
            raise ValueError("Invalid registration")
        if len(self.redirects) == 1 and self.redirects[0] in HOSTED:
            if not self.issuer.startswith("https://"):
                raise ValueError("Hosted clients require HTTPS")
            return self
        for uri in self.redirects:
            url = urlsplit(uri)
            if (
                not re.fullmatch(
                    r"http://(?:127\.0\.0\.1|localhost|\[::1\]):[0-9]{1,5}/[A-Za-z0-9_./~-]{0,192}",
                    uri,
                )
                or not url.port
                or url.port < 1024
            ):
                raise ValueError("Local redirect required")
        return self

    @property
    def display_name(self) -> str:
        return HOSTED.get(self.redirects[0], self.name)


class _Permission(StrictBaseModel):
    scope: str = SCOPE
    resource: str
    issuer: str
    client_id: str
    company_id: str
    user_id: str
    started_at: Instant
    namespace: str
    contracts: dict[str, str]
    targets: dict[str, str]
    assistants: list[AssistantBinding] = Field(default_factory=list, max_length=ASSISTANT_LIMIT)

    @model_validator(mode="after")
    def check_resource(self) -> Self:
        if self.resource != self.issuer + RESOURCE_PATH:
            raise ValueError("Invalid MCP resource")
        if self.assistants:
            ids = {binding.flow_id for binding in self.assistants}
            target = self.targets.get("flows")
            if (
                len(ids) != len(self.assistants)
                or "flows.run_assistant" not in self.contracts
                or self.scope != SCOPES
                or (target is not None and ids != {target})
            ):
                raise ValueError("Invalid assistant grant")
        return self

    async def require_workspace(self) -> None:
        try:
            _ = await current_workspace(self.company_id, self.user_id, delegated_at=self.started_at)
        except PlatformAccessDeniedError as exc:
            raise ValueError("Workspace access revoked") from exc

    @property
    def methods(self) -> list[str]:
        return list(self.contracts)


class Authorization(_Permission):
    redirect_uri: str
    challenge: str
    state: str


class Grant(_Permission):
    expires: Instant


def _index(issuer: str, company_id: str, user_id: str) -> str:
    return _key("account", "\x00".join((issuer, company_id, user_id)))


class ActionUse(StrictBaseModel):
    method: str
    completed_at: Instant


class Connection(StrictBaseModel):
    grant_id: str
    client_name: str
    grant: Grant
    connected: bool
    last_action: ActionUse | None


class McpAccess:
    def __init__(self, redis_client: RedisClient) -> None:
        self._redis: RedisClient = redis_client

    async def _save(self, kind: str, value: str, ttl: int, prefix: str = "") -> str:
        secret = prefix + secrets.token_urlsafe(32)
        if not await self._redis.set_nx(_key(kind, secret), value, ttl):
            raise RuntimeError("Authorization store unavailable")
        return secret

    async def remember_login(self, issuer: str, query: str, client_id: str) -> str:
        """Keep the authorization request out of login redirects and their referrers."""
        _ = await self.client(issuer, client_id)
        if len(query) > 8192:
            raise ValueError("Invalid authorization request")
        return await self._save("login", issuer + "\n" + query, 600)

    async def resume_login(self, issuer: str, ticket: str) -> str:
        raw = await self._redis.getdel(_key("login", ticket))
        if not raw or not raw.startswith(issuer + "\n"):
            raise ValueError("Invalid or expired login")
        return raw.split("\n", 1)[1]

    async def allow_discovery(self, issuer: str, peer: str) -> bool:
        return await self._within_limit(_key("discovery", issuer + "\x00" + peer), 120)

    async def allow_registration(self, host: str) -> bool:
        return await self._within_limit(_key("limit", host), 30)

    async def allow_request(self, handle: str) -> bool:
        return await self._within_limit(_key("traffic", handle), _REQUESTS_PER_MINUTE)

    async def _within_limit(self, key: str, maximum: int) -> bool:
        script = "local n=redis.call('INCR',KEYS[1]);if n==1 then redis.call('EXPIRE',KEYS[1],60) end;return n"
        count = await self._redis.eval(script, 1, key)
        return isinstance(count, int) and 0 < count <= maximum

    async def register(self, client: RegisteredClient) -> str:
        return await self._save("client", client.model_dump_json(), 90 * 86400)

    async def client(self, issuer: str, client_id: str) -> RegisteredClient:
        raw = await self._redis.get(_key("client", client_id))
        if raw is None:
            raise ValueError("Unknown client")
        client = RegisteredClient.model_validate_json(raw)
        if client.issuer != issuer:
            raise ValueError("Unknown client")
        return client

    async def begin(self, request: Authorization) -> tuple[str, str]:
        await request.require_workspace()
        client = await self.client(request.issuer, request.client_id)
        if (
            request.redirect_uri not in client.redirects
            or not re.fullmatch(r"[A-Za-z0-9_-]{43}", request.challenge)
            or not 1 <= len(request.state) <= 1024
        ):
            raise ValueError("Invalid authorization")
        return await self._save("pending", request.model_dump_json(), 300), client.display_name

    async def consent(
        self,
        ticket: str,
        *,
        issuer: str,
        company_id: str,
        user_id: str,
        selected: list[str],
        targets: dict[str, str],
        assistants: list[AssistantBinding],
        propose: bool = False,
    ) -> tuple[Authorization, str | None]:
        raw = await self._redis.getdel(_key("pending", ticket))
        if raw is None:
            raise ValueError("Expired authorization")
        auth = Authorization.model_validate_json(raw)
        if (
            auth.issuer != issuer
            or auth.company_id != company_id
            or auth.user_id != user_id
            or not set(selected) <= set(auth.methods)
        ):
            raise ValueError("Invalid consent")
        if not selected:
            return auth, None
        await auth.require_workspace()
        if not propose:
            auth.scope = SCOPE
        auth.targets = targets
        auth.contracts = {name: auth.contracts[name] for name in sorted(set(selected))}
        auth.assistants = assistants
        return auth, await self._save("code", auth.model_dump_json(), 60)

    async def exchange(
        self,
        *,
        issuer: str,
        client_id: str,
        code: str,
        verifier: str,
        redirect: str,
        scope: str | None = None,
    ) -> JsonObject:
        raw = await self._redis.getdel(_key("code", code))
        if raw is None:
            raise ValueError("Invalid code")
        auth = Authorization.model_validate_json(raw)
        if (
            auth.client_id != client_id
            or issuer != auth.issuer
            or redirect != auth.redirect_uri
            or (scope is not None and scope != auth.scope)
            or not re.fullmatch(r"[a-zA-Z0-9._~-]{43,128}", verifier)
            or not verify_pkce_s256(code_verifier=verifier, code_challenge=auth.challenge)
        ):
            raise ValueError("Invalid exchange")
        await auth.require_workspace()
        grant = Grant(
            started_at=auth.started_at,
            resource=auth.resource,
            issuer=issuer,
            client_id=client_id,
            company_id=auth.company_id,
            user_id=auth.user_id,
            namespace=auth.namespace,
            contracts=auth.contracts,
            scope=auth.scope,
            targets=auth.targets,
            assistants=auth.assistants,
            expires=utcnow() + timedelta(seconds=_GRANT_TTL),
        )
        handle = await self._save("grant", grant.model_dump_json(), _GRANT_TTL)
        script = "redis.call('SADD',KEYS[1],ARGV[1]);return redis.call('EXPIRE',KEYS[1],ARGV[2])"
        indexed = await self._redis.eval(
            script, 1, _index(issuer, auth.company_id, auth.user_id), handle, _GRANT_TTL
        )
        if indexed != 1:
            raise RuntimeError("Cannot register grant")
        tokens = await self._issue(handle, _GRANT_TTL, grant.scope)
        logger.info(
            "mcp.grant_issued",
            grant_ref=grant_reference(handle),
            client_id=grant.client_id,
            company_id=grant.company_id,
            user_id=grant.user_id,
            methods=grant.methods,
        )
        return tokens

    async def connections(self, issuer: str, company_id: str, user_id: str) -> list[Connection]:
        key = _index(issuer, company_id, user_id)
        result: list[Connection] = []
        for handle in sorted(await self._redis.smembers(key)):
            try:
                grant = await self.require_grant(handle, issuer)
            except ValueError:
                _ = await self._redis.srem(key, handle)
                continue
            if grant.user_id != user_id or grant.company_id != company_id:
                continue
            try:
                name = (await self.client(issuer, grant.client_id)).display_name
            except ValueError:
                # Registration can expire before the last grant. Keep revocation available.
                name = grant.client_id
            latest = await self._redis.get(_key("last_action", handle))
            result.append(
                Connection(
                    grant_id=handle,
                    client_name=name,
                    grant=grant,
                    connected=await self._redis.exists(_key("seen", handle)) > 0,
                    last_action=ActionUse.model_validate_json(latest) if latest else None,
                )
            )
        return sorted(result, key=lambda item: item.grant.expires, reverse=True)

    async def acknowledge(self, handle: str, *, method: str | None = None) -> None:
        """Keep only the latest successful action, never its arguments or result."""
        if method is None:
            key, value = "seen", "1"
        else:
            key = "last_action"
            value = ActionUse(method=method, completed_at=utcnow()).model_dump_json()
        # A response finishing after disconnect must not recreate activity records.
        script = (
            "local ttl=redis.call('TTL',KEYS[1]);"
            "if ttl>0 then redis.call('SET',KEYS[2],ARGV[1],'EX',ttl) end;return ttl"
        )
        _ = await self._redis.eval(script, 2, grant_key(handle), _key(key, handle), value)

    async def disconnect(self, issuer: str, company_id: str, user_id: str, handle: str) -> None:
        grant = await self._stored_grant(grant_key(handle), issuer)
        if grant.company_id != company_id or grant.user_id != user_id:
            raise ValueError("Grant outside account")
        await self._remove(handle, grant, "user")

    async def _remove(self, handle: str, grant: Grant, reason: str) -> None:
        _ = await self._redis.delete(
            grant_key(handle), _key("seen", handle), _key("last_action", handle)
        )
        _ = await self._redis.srem(_index(grant.issuer, grant.company_id, grant.user_id), handle)
        logger.info(
            "mcp.grant_revoked",
            grant_ref=grant_reference(handle),
            client_id=grant.client_id,
            company_id=grant.company_id,
            user_id=grant.user_id,
            reason=reason,
        )

    async def _issue(self, handle: str, ttl: int, scope: str) -> JsonObject:
        duration = min(ttl, _ACCESS_TTL)
        return {
            "access_token": await self._save("access", handle, duration, ACCESS_PREFIX),
            "refresh_token": await self._save("refresh", handle, ttl, "mcr_"),
            "expires_in": duration,
            "token_type": "Bearer",
            "scope": scope,
        }

    async def require_grant(self, handle: str, issuer: str) -> Grant:
        return await self.grant_at(grant_key(handle), issuer)

    async def grant_at(self, key: str, issuer: str) -> Grant:
        grant = await self._stored_grant(key, issuer)
        await grant.require_workspace()
        return grant

    async def _stored_grant(self, key: str, issuer: str) -> Grant:
        if not re.fullmatch(r"mcp:oauth:grant:[a-f0-9]{64}", key):
            raise ValueError("Invalid grant reference")
        raw = await self._redis.get(key)
        if raw is None:
            raise ValueError("Revoked grant")
        grant = Grant.model_validate_json(raw)
        if grant.issuer != issuer or grant.expires <= utcnow():
            raise ValueError("Invalid grant")
        return grant

    async def refresh(
        self, *, issuer: str, client_id: str, refresh_token: str, scope: str | None = None
    ) -> JsonObject:
        handle = await self._redis.get(_key("refresh", refresh_token))
        if not handle:
            raise ValueError("Invalid refresh token")
        grant = await self.require_grant(handle, issuer)
        ttl = int((grant.expires - utcnow()).total_seconds())
        if client_id != grant.client_id or ttl < 1 or (scope is not None and scope != grant.scope):
            raise ValueError("Invalid client")
        if not await self._redis.set_nx(_key("spent", refresh_token), "1", ttl):
            await self._remove(handle, grant, "refresh_replay")
            raise ValueError("Refresh replay")
        return await self._issue(handle, ttl, grant.scope)

    async def revoke(self, issuer: str, client_id: str, token: str) -> None:
        kind = "access" if token.startswith(ACCESS_PREFIX) else "refresh"
        handle = await self._redis.get(_key(kind, token))
        if handle:
            try:
                grant = await self._stored_grant(grant_key(handle), issuer)
            except ValueError:
                return
            if grant.client_id == client_id:
                await self._remove(handle, grant, "client")

    async def claims(self, token: str, issuer: str) -> TokenData | None:
        handle = await self._redis.get(_key("access", token))
        if not handle:
            return None
        try:
            grant = await self.require_grant(handle, issuer)
        except ValueError:
            return None
        now = utcnow()
        return TokenData(
            user_id=grant.user_id,
            company_id=grant.company_id,
            token_type=TokenType.API,
            exp=min(grant.expires, now + timedelta(seconds=_ACCESS_TTL)),
            iat=grant.started_at,
            metadata={
                "auth_kind": "mcp",
                "mcp_client": grant.client_id,
                "mcp_grant": handle,
                "mcp_contracts": dict(grant.contracts),
                "mcp_namespace": grant.namespace,
                "mcp_targets": dict(grant.targets),
                "mcp_assistants": [item.model_dump(mode="json") for item in grant.assistants],
            },
        )
