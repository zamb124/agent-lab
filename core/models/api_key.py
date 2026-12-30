"""API-ключ компании. Таблица ``api_keys`` в ``platform_shared``."""

import hashlib
import json
import secrets
from base64 import urlsafe_b64encode
from datetime import datetime, timedelta
from typing import ClassVar, Literal, Self
from uuid import UUID

from oxyde import Field as DbField
from oxyde import Q, atomic
from pydantic import SerializerFunctionWrapHandler, model_serializer

from core.context import require_active_company
from core.models.platform_model import PlatformModel, instant_field
from core.models.router_key import ROUTER_KEY_PREFIX, ROUTER_SCOPE, RouterKeyPolicy
from core.models.router_key_change import RouterKeyAction, RouterKeyChange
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
    previous_hash: str | None = DbField(default=None, db_index=True)
    previous_valid_until: datetime | None = instant_field(default=None)
    previous_last_used: datetime | None = instant_field(default=None)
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
        _ = payload.pop("key_hash", None)
        _ = payload.pop("previous_hash", None)
        return payload

    @staticmethod
    def router_key_id(company_id: str, created_by: str, issuance_id: UUID) -> str:
        """Scope the public id to one issuer and one draft. The secret is independently random."""
        identity = json.dumps(["router-key-v1", company_id, created_by, issuance_id.hex], separators=(",", ":"))
        value = hashlib.sha256(identity.encode()).digest()[:16]
        return "key_" + urlsafe_b64encode(value).decode("ascii").rstrip("=")

    @staticmethod
    def _credential(prefix: str) -> tuple[str, str]:
        secret = prefix + secrets.token_urlsafe(32)
        return secret, hashlib.sha256(secret.encode()).hexdigest()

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
        secret, digest = cls._credential(prefix)
        async with atomic(using="shared"):
            record = await cls.objects.create(
                instance=cls(
                    key_id=key_id,
                    company_id=company_id,
                    name=name,
                    key_hash=digest,
                    key_prefix=secret[:12],
                    scopes=scopes,
                    router_policy=model_json_object(router_policy) if router_policy else None,
                    created_by=created_by,
                )
            )
            if router_policy is not None:
                await record._log_change(created_by, "issued")
        return record, secret

    @classmethod
    def _require_company(cls, company_id: str) -> str:
        active_company_id = require_active_company().company_id
        if company_id != active_company_id:
            raise ValueError("company_id does not match the active company")
        return company_id

    @classmethod
    async def page_by_created_at_desc(
        cls, company_id: str, *, limit: int, offset: int,
        view: Literal["platform", "active", "router_archive"],
    ) -> tuple[list[Self], int]:
        archive = view == "router_archive"
        query = cls.objects.filter(company_id=cls._require_company(company_id), revoked=archive)
        if view != "active":
            query = query.filter(router_policy__isnull=not archive)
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

    def accepts_router_generation(self, token: str) -> bool:
        """Check the presented generation again after waiting for the account lock."""
        return self._generation_current(hashlib.sha256(token.encode()).hexdigest(), utcnow())

    def _generation_current(self, digest: str, now: datetime) -> bool:
        return self.key_hash == digest or (
            self.previous_hash == digest and self.previous_valid_until is not None and now < self.previous_valid_until
        )

    @classmethod
    async def active_router_key(cls, token: str, *, mark_used: bool = False) -> Self | None:
        if not token.startswith(ROUTER_KEY_PREFIX):
            return None
        digest = hashlib.sha256(token.encode()).hexdigest()
        query = cls.objects.filter(revoked=False, paused=False, router_policy__isnull=False).filter(
            Q(key_hash=digest) | Q(previous_hash=digest)
        )
        # Admission holds this lock until the reservation commits. Check the clock
        # after waiting for a concurrent rotation, including at the exact cutoff.
        record = await (query.for_update() if mark_used else query).get_or_none()
        if record is None:
            return None
        now = utcnow()
        if not record._generation_current(digest, now):
            return None
        if mark_used and record.key_hash == digest:
            record.last_used = now
            _ = await record.save(update_fields=["last_used"])
        elif mark_used:
            record.previous_last_used = now
            _ = await record.save(update_fields=["previous_last_used"])
        return record

    @classmethod
    async def touch_last_used(cls, key_id: str, company_id: str) -> None:
        affected = await cls.objects.filter(key_id=key_id, company_id=company_id).update(
            last_used=utcnow()
        )
        if affected == 0:
            raise ValueError(f"API key {key_id} not found")

    @classmethod
    async def _lock_active(cls, key_id: str, company_id: str) -> Self | None:
        return await cls.objects.filter(
            key_id=key_id, company_id=cls._require_company(company_id), revoked=False,
        ).for_update().get_or_none()

    @classmethod
    async def update_name_by_key_id(cls, key_id: str, company_id: str, name: str, actor_id: str) -> Self | None:
        async with atomic(using="shared"):
            key = await cls._lock_active(key_id, company_id)
            if key is None or key.name == name:
                return key
            key.name = name
            await key._commit_change(actor_id, "renamed", ["name"])
            return key

    @classmethod
    async def rotate(
        cls, key_id: str, company_id: str, actor_id: str, *, revision: int,
        mode: Literal["immediate", "hour", "day", "finish"],
    ) -> tuple[Self, str | None] | None:
        """Replace only credential material. The grant and its ledger retain one identity."""
        async with atomic(using="shared"):
            key = await cls._lock_active(key_id, company_id)
            if key is None or key.router_policy is None:
                return None
            now = utcnow()
            expires = RouterKeyPolicy.model_validate(key.router_policy).expires_at
            overlapping = key.previous_valid_until is not None and key.previous_valid_until > now
            if revision != key.revision:
                raise KeyStateConflict
            if mode == "finish":
                if not overlapping:
                    raise KeyStateConflict
                key.previous_hash = None
                key.previous_valid_until = now
                await key._commit_change(actor_id, "overlap_ended", ["previous_hash", "previous_valid_until"])
                return key, None
            if key.paused or expires <= now or (overlapping and mode != "immediate"):
                raise KeyStateConflict
            hours = {"immediate": 0, "hour": 1, "day": 24}[mode]
            key.previous_hash = key.key_hash if hours else None
            key.previous_valid_until = min(now + timedelta(hours=hours), expires) if hours else None
            key.previous_last_used = key.last_used
            secret, key.key_hash = cls._credential(ROUTER_KEY_PREFIX)
            key.key_prefix = secret[:12]
            key.last_used = None
            await key._commit_change(actor_id, "rotated", [
                "previous_hash", "previous_valid_until", "previous_last_used", "key_hash", "key_prefix", "last_used",
            ])
            return key, secret

    @classmethod
    async def revoke_for_authority_by_key_id_asc(cls, company_id: str, actor_id: str) -> int:
        """Caller holds the same company lock as issuance. Include paused and overlapping keys."""
        keys = await cls.objects.filter(company_id=company_id, revoked=False).order_by("key_id").for_update().all()
        for key in keys:
            await key._revoke(actor_id)
        return len(keys)

    async def _revoke(self, actor_id: str) -> None:
        self.revoked = True
        self.paused = False
        self.previous_hash = None
        self.previous_valid_until = None
        await self._commit_change(actor_id, "revoked", ["revoked", "paused", "previous_hash", "previous_valid_until"])

    @classmethod
    async def change_access(
        cls, key_id: str, company_id: str, actor_id: str, action: Literal["paused", "resumed", "revoked"],
        *, revision: int | None = None,
    ) -> Self | None:
        """Lock the same row as admission. Revocation is terminal even for a paused key."""
        async with atomic(using="shared"):
            key = await cls._lock_active(key_id, company_id)
            if key is None:
                return None
            if action == "revoked":
                await key._revoke(actor_id)
                return key
            if key.router_policy is None:
                return None
            if key.revision != revision or key.paused == (action == "paused"):
                raise KeyStateConflict
            if action == "resumed" and RouterKeyPolicy.model_validate(key.router_policy).expires_at <= utcnow():
                raise KeyStateConflict
            key.paused = action == "paused"
            await key._commit_change(actor_id, action, ["paused"])
            return key

    async def _commit_change(self, actor_id: str, action: RouterKeyAction, fields: list[str]) -> None:
        if self.router_policy is not None:
            self.revision += 1
            fields.append("revision")
        _ = await self.save(update_fields=fields)
        if self.router_policy is not None:
            await self._log_change(actor_id, action)

    async def _log_change(self, actor_id: str, action: RouterKeyAction) -> None:
        await RouterKeyChange.append(
            company_id=self.company_id, key_id=self.key_id, revision=self.revision, actor_id=actor_id, action=action,
            overlap_until=self.previous_valid_until if action == "rotated" else None,
        )
