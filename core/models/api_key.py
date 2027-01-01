"""API-ключ компании. Таблица ``api_keys`` в ``platform_shared``."""

import hashlib
import json
import secrets
from base64 import urlsafe_b64encode
from datetime import datetime, timedelta
from time import monotonic
from typing import ClassVar, Literal, Self
from uuid import UUID

from oxyde import Field as DbField
from oxyde import atomic, execute_raw
from oxyde.db.transaction import get_active_transaction
from pydantic import PrivateAttr, SerializerFunctionWrapHandler, model_serializer

from core.context import require_active_company
from core.models.base import StrictBaseModel
from core.models.platform_model import PlatformModel, instant_field
from core.models.router_key import ROUTER_KEY_PREFIX, ROUTER_SCOPE, RouterKeyPolicy
from core.models.router_key_change import RouterKeyAction, RouterKeyChange
from core.types import (
    JsonObject,
    model_json_object,
    require_json_object,
    require_serializer_json_object,
)
from core.utils.time import Instant, format_instant, utcnow


class KeyStateConflict(Exception):
    """The administrator must review the current revision or expiration."""


class RouterKeyAccess(StrictBaseModel):
    """Only the presented key generation. No API key, hash, name or adjacent generation."""

    key_id: str
    company_id: str
    created_by: str
    revision: int
    policy: RouterKeyPolicy
    last_used: Instant | None
    observed_at: Instant
    valid_until: Instant
    _deadline: float = PrivateAttr(default=0.0)

    @classmethod
    def from_snapshot(cls, data: str, started: float) -> Self:
        access = cls.model_validate_json(data)
        # Start *before* the read. The account lock or even the DB round trip
        # can outlive the overlap. A slow host clock must not prolong a grant.
        access._deadline = started + (access.valid_until - access.observed_at).total_seconds()
        return access

    def valid(self) -> bool:
        return monotonic() < self._deadline and utcnow() < self.valid_until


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

    @classmethod
    async def router_generation(
        cls, record: RouterKeyAccess, *, previous: bool, mark_used: bool, projected: bool = False,
    ) -> RouterKeyAccess | None:
        """Resolve only the signed generation. No credential material leaves the database."""
        if mark_used and get_active_transaction("shared") is None:
            raise RuntimeError("Router key use requires an admission transaction")
        started = monotonic()
        rows = await execute_raw(
            """
            SELECT router_invocation_scope(router_key_access((
                SELECT CASE WHEN $3 THEN previous_hash ELSE key_hash END
                  FROM api_keys WHERE key_id = $1 AND revision = $2
            ), $4), CASE WHEN $5::text IS NOT NULL THEN ARRAY(
                SELECT jsonb_array_elements_text($5::text::jsonb)
            ) END)::text AS grant_data
            """,
            [record.key_id, record.revision, previous, mark_used,
             json.dumps(list(record.policy.grants)) if projected else None], using="shared",
        )
        data = require_json_object(rows[0], "Router key")["grant_data"]
        if data is None:
            return None
        if not isinstance(data, str):
            raise TypeError("Invalid Router key projection")
        access = RouterKeyAccess.from_snapshot(data, started)
        return access if access.valid() else None

    @classmethod
    async def router_catalog_key(cls, key_id: str) -> RouterKeyAccess | None:
        """The publisher needs the grant, never either credential or digest."""
        started = monotonic()
        rows = await execute_raw(
            "SELECT router_key_access(key_hash, false)::text AS grant_data FROM api_keys WHERE key_id = $1",
            [key_id], using="shared",
        )
        data = require_json_object(rows[0])["grant_data"] if rows else None
        return RouterKeyAccess.from_snapshot(data, started) if isinstance(data, str) else None

    @classmethod
    async def router_catalog_stamp(cls, grant: RouterKeyAccess, dependencies: list[str]) -> str | None:
        rows = await execute_raw(
            """
            SELECT router_catalog_stamp(a, ARRAY(SELECT jsonb_array_elements_text($3::text::jsonb)))::text AS stamp
              FROM api_keys a WHERE a.key_id = $1 AND a.revision = $2
               AND a.company_id = $4 AND a.created_by = $5 AND a.router_policy = $6::text::jsonb
            """,
            [grant.key_id, grant.revision, json.dumps(dependencies), grant.company_id, grant.created_by,
             grant.policy.model_dump_json()], using="shared",
        )
        stamp = require_json_object(rows[0])["stamp"] if rows else None
        return stamp if isinstance(stamp, str) else None

    @classmethod
    async def save_router_catalog(
        cls, grant: RouterKeyAccess, release: str, dependencies: list[str], stamp: str,
        until: Instant, models: list[JsonObject], bindings: dict[str, JsonObject], readiness_proof: str | None,
    ) -> bool:
        rows = await execute_raw(
            """
            WITH inputs AS (SELECT ARRAY(SELECT jsonb_array_elements_text($3::text::jsonb)) AS ids)
            INSERT INTO router_catalogs(key_id, release, model_ids, stamp, valid_until, models, bindings, readiness_proof)
            SELECT a.key_id, $2, inputs.ids, $4::text::jsonb, $5::text::timestamptz, $6::text::jsonb, $8::text::jsonb, $9::text
              FROM api_keys a CROSS JOIN inputs
             WHERE a.key_id = $1 AND a.revision = $7 AND NOT a.revoked AND NOT a.paused
               AND router_catalog_stamp(a, inputs.ids) = $4::text::jsonb
               AND clock_timestamp() < $5::text::timestamptz
            ON CONFLICT (key_id, release) DO UPDATE SET
                model_ids = excluded.model_ids, stamp = excluded.stamp,
                valid_until = excluded.valid_until, models = excluded.models, bindings = excluded.bindings,
                readiness_proof = excluded.readiness_proof
            RETURNING key_id
            """,
            [grant.key_id, release, json.dumps(dependencies), stamp, format_instant(until), json.dumps(models),
             grant.revision, json.dumps(bindings), readiness_proof], using="shared",
        )
        return bool(rows)

    @classmethod
    async def router_catalog_current(
        cls, key_id: str, release: str, publication_id: str, bindings: JsonObject,
    ) -> bool:
        """Revalidate the exact publication inside the reservation transaction."""
        rows = await execute_raw(
            """
            SELECT 1 FROM router_catalogs p JOIN api_keys a USING (key_id)
             WHERE p.key_id = $1 AND p.release = $2
               AND p.valid_until > clock_timestamp()
               AND p.stamp = router_catalog_stamp(a, p.model_ids)
               AND p.publication_id = $3::text::uuid AND p.bindings @> $4::text::jsonb
             FOR SHARE OF p
            """, [key_id, release, publication_id, json.dumps(bindings)], using="shared",
        )
        return bool(rows)

    @classmethod
    async def pending_router_catalogs_by_key_id_asc(
        cls, release: str, after: str, limit: int, *, executable: bool = False,
    ) -> list[str]:
        rows = await execute_raw(
            """
            SELECT a.key_id FROM api_keys a
              LEFT JOIN router_catalogs p ON p.key_id = a.key_id AND p.release = $1
             WHERE a.key_id > $2 AND a.router_policy IS NOT NULL AND NOT a.revoked AND NOT a.paused
               AND (a.router_policy->>'expires_at')::timestamptz > statement_timestamp()
               AND (p.bindings IS NULL OR p.valid_until <= statement_timestamp()
                    OR ($4::boolean AND p.readiness_proof IS NULL AND p.bindings <> '{}'::jsonb)
                    OR p.stamp IS DISTINCT FROM router_catalog_stamp(a, p.model_ids))
             ORDER BY a.key_id LIMIT $3
            """, [release, after, limit, executable], using="shared",
        )
        return [str(require_json_object(row)["key_id"]) for row in rows]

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
    async def lock_for_authority_by_key_id_asc(cls, company_id: str) -> list[Self]:
        """Lock every live generation, including paused keys, before the company."""
        return await cls.objects.filter(company_id=company_id, revoked=False).order_by("key_id").for_update().all()

    @classmethod
    async def revoke_locked_for_authority(cls, company_id: str, actor_id: str, keys: list[Self]) -> int:
        """Caller holds all returned rows and the same company lock as issuance."""
        if any(key.company_id != company_id or key.revoked for key in keys):
            raise ValueError("Invalid authority key set")
        # Locked rows cannot disappear or change company. Any extra row was
        # issued while we waited. Never acquire that key after the company.
        if await cls.objects.filter(company_id=company_id, revoked=False).count() != len(keys):
            raise KeyStateConflict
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
