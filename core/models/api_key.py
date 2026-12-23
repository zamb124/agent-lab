"""API-ключ компании. Таблица ``api_keys`` в ``platform_shared``."""

import hashlib
import json
import secrets
from base64 import urlsafe_b64encode
from datetime import datetime
from typing import ClassVar, Literal, Self
from uuid import UUID

from oxyde import Field as DbField
from oxyde import Index, atomic
from pydantic import SerializerFunctionWrapHandler, model_serializer

from core.context import require_active_company
from core.models.platform_model import PlatformModel, instant_field
from core.models.router_key import ROUTER_KEY_PREFIX, ROUTER_SCOPE, RouterKeyPolicy
from core.types import JsonObject, model_json_object, require_serializer_json_object
from core.utils.time import utcnow


class KeyStateConflict(Exception):
    """The administrator must review the current revision or expiration."""


class ApiKeyRecord(PlatformModel):
    """Ключ компании. ``key_hash`` хранится в таблице и не попадает в JSON."""

    __database_alias__: ClassVar[str | None] = "shared"
    __global_model__: ClassVar[bool] = True

    key_id: str = DbField(db_pk=True)

    class Meta:
        is_table: bool = True
        table_name: str = "api_keys"

    company_id: str = DbField(db_index=True)
    name: str = DbField()
    key_hash: str = DbField(db_unique=True)
    key_prefix: str = DbField()
    scopes: list[str] = DbField(default_factory=list, db_type="JSONB")
    router_policy: JsonObject | None = DbField(default=None, db_type="JSONB")
    created_by: str = DbField(db_index=True)
    revoked: bool = DbField(default=False, db_index=True)
    paused: bool = DbField(default=False)
    revision: int = DbField(default=0)
    created_at: datetime = instant_field(default_factory=utcnow, db_index=True)
    last_used: datetime | None = instant_field(default=None)

    @model_serializer(mode="wrap", when_used="json")
    def _json_without_key_hash(self, handler: SerializerFunctionWrapHandler) -> JsonObject:
        payload = require_serializer_json_object(handler, self, "ApiKeyRecord")
        if "key_hash" in payload:
            del payload["key_hash"]
        return payload

    @staticmethod
    def router_key_id(company_id: str, created_by: str, issuance_id: UUID) -> str:
        """Scope the public id to one issuer and one draft. The secret is independently random."""
        identity = json.dumps(["router-key-v1", company_id, created_by, issuance_id.hex], separators=(",", ":"))
        value = hashlib.sha256(identity.encode()).digest()[:16]
        return "key_" + urlsafe_b64encode(value).decode("ascii").rstrip("=")

    @classmethod
    async def issue(
        cls, *, company_id: str, name: str, scopes: list[str], created_by: str,
        router_policy: RouterKeyPolicy | None = None, router_issuance_id: UUID | None = None,
    ) -> tuple[Self, str]:
        """Единственная вставка. В открытом виде секрет доступен только вызывающему."""
        if router_policy is None:
            if ROUTER_SCOPE in scopes or router_issuance_id is not None:
                raise ValueError("Router policy required")
            prefix = "hum_"
            key_id = f"key_{secrets.token_urlsafe(16)}"
        else:
            if router_issuance_id is None or scopes != [ROUTER_SCOPE] or router_policy.expires_at <= utcnow():
                raise ValueError("Invalid Router scope or expiry")
            prefix = ROUTER_KEY_PREFIX
            key_id = cls.router_key_id(company_id, created_by, router_issuance_id)
        secret = prefix + secrets.token_urlsafe(32)
        async with atomic(using="shared"):
            record = await cls.objects.create(
                instance=cls(
                    key_id=key_id,
                    company_id=company_id,
                    name=name,
                    key_hash=hashlib.sha256(secret.encode()).hexdigest(),
                    key_prefix=secret[:12],
                    scopes=scopes,
                    router_policy=model_json_object(router_policy) if router_policy else None,
                    created_by=created_by,
                )
            )
            if router_policy is not None:
                await RouterKeyChange.append(record, created_by, "issued")
        return record, secret

    @classmethod
    def _require_company(cls, company_id: str) -> str:
        active_company_id = require_active_company().company_id
        if company_id != active_company_id:
            raise ValueError("company_id does not match the active company")
        return company_id

    @classmethod
    async def page_active_by_created_at_desc(
        cls,
        company_id: str,
        *,
        limit: int = 200,
        offset: int = 0,
        include_router: bool = False,
    ) -> tuple[list[Self], int]:
        """Окно не отозванных ключей компании, ORDER BY created_at DESC. limit по умолчанию 200, offset по умолчанию 0. company_id не активной компании — ValueError."""
        scoped_company_id = cls._require_company(company_id)
        query = cls.objects.filter(company_id=scoped_company_id, revoked=False)
        if not include_router:
            query = query.filter(router_policy__isnull=True)
        total = await query.count()
        rows = await (
            query.order_by("-created_at", "key_id")
            .limit(limit)
            .offset(offset)
            .all()
        )
        return rows, total

    @classmethod
    async def active_by_hash(cls, key_hash: str) -> Self | None:
        return await cls.objects.filter(key_hash=key_hash, revoked=False, router_policy__isnull=True).get_or_none()

    @classmethod
    async def active_router_key(cls, token: str, *, mark_used: bool = False) -> Self | None:
        if not token.startswith(ROUTER_KEY_PREFIX):
            return None
        digest = hashlib.sha256(token.encode()).hexdigest()
        query = cls.objects.filter(key_hash=digest, revoked=False, paused=False, router_policy__isnull=False)
        if mark_used:
            # UPDATE takes the row lock. The admission transaction rolls this timestamp back on denial.
            rows = await query.update(last_used=utcnow(), returning=True)
            return rows[0] if rows else None
        return await query.get_or_none()

    @classmethod
    async def touch_last_used(cls, key_id: str, company_id: str) -> None:
        affected = await cls.objects.filter(key_id=key_id, company_id=company_id).update(
            last_used=utcnow()
        )
        if affected == 0:
            raise ValueError(f"API key {key_id} not found")

    @classmethod
    async def update_name_by_key_id(cls, key_id: str, company_id: str, name: str) -> Self | None:
        """Возвращает ту же версию строки, которую обновила команда."""
        rows = await cls.objects.filter(
            key_id=key_id,
            company_id=cls._require_company(company_id),
            revoked=False,
        ).update(name=name, returning=True)
        return rows[0] if rows else None

    @classmethod
    async def change_access(
        cls, key_id: str, company_id: str, actor_id: str, action: Literal["paused", "resumed", "revoked"],
        *, revision: int | None = None,
    ) -> Self | None:
        """Lock the same row as admission. Revocation is terminal even for a paused key."""
        async with atomic(using="shared"):
            key = await cls.objects.filter(
                key_id=key_id, company_id=cls._require_company(company_id), revoked=False,
            ).for_update().get_or_none()
            if key is None:
                return None
            if action == "revoked":
                key.revoked = True
            else:
                if key.router_policy is None:
                    return None
                if key.revision != revision or key.paused == (action == "paused"):
                    raise KeyStateConflict
                if action == "resumed" and RouterKeyPolicy.model_validate(key.router_policy).expires_at <= utcnow():
                    raise KeyStateConflict
            key.paused = action == "paused"
            key.revision += 1
            _ = await key.save(update_fields=["paused", "revoked", "revision"])
            if key.router_policy is not None:
                await RouterKeyChange.append(key, actor_id, action)
            return key


class RouterKeyChange(PlatformModel):
    """Append-only journal. No secret, hash, prefix or user-entered key name."""

    __database_alias__: ClassVar[str | None] = "shared"
    __global_model__: ClassVar[bool] = True

    change_id: str = DbField(db_pk=True)
    company_id: str = DbField()
    key_id: str = DbField()
    revision: int = DbField()
    actor_id: str = DbField()
    action: str = DbField()
    created_at: datetime = instant_field(default_factory=utcnow)

    class Meta:
        is_table: bool = True
        table_name: str = "router_key_changes"
        indexes: list[Index] = [Index(["company_id", "key_id", "revision"], unique=True)]

    @classmethod
    async def append(
        cls, key: ApiKeyRecord, actor_id: str, action: Literal["issued", "paused", "resumed", "revoked"],
    ) -> None:
        _ = await cls.objects.create(instance=cls(
            change_id=f"{key.key_id}:{key.revision}", company_id=key.company_id, key_id=key.key_id,
            actor_id=actor_id, action=action, revision=key.revision,
        ))
