"""Cross-store version for direct company relations. No authorization decisions here."""

from __future__ import annotations

from collections.abc import Set
from typing import ClassVar

from oxyde import Field as DbField
from oxyde import atomic, execute_raw
from oxyde.db.transaction import get_active_transaction

from core.db.transaction import set_local_lock_timeout
from core.models.identity_models.company import Company
from core.models.identity_models.contracts import UserStatus
from core.models.identity_models.user import User
from core.models.platform_model import PlatformModel
from core.types import require_json_object


class GrantUpdatePending(Exception):
    """The OpenFGA update is in flight or its outcome needs reconciliation."""


class CompanyGrantEpoch(PlatformModel):
    """One row per company and subject. Only the OpenFGA writer can advance it."""

    __database_alias__: ClassVar[str | None] = "shared"
    __global_model__: ClassVar[bool] = True

    scope: str = DbField(db_pk=True)
    revision: int = DbField(db_type="BIGINT", default=0)
    pending: int = DbField(default=0)
    uncertain: bool = DbField(default=False)

    class Meta:
        is_table: bool = True
        table_name: str = "company_grant_epochs"

    @classmethod
    async def begin_changes(cls, scopes: Set[str]) -> None:
        """Publish the fence before contacting OpenFGA. Never hold a row lock over HTTP."""
        if get_active_transaction("shared") is not None:
            raise RuntimeError("Company grant changes must start outside a shared transaction")
        async with atomic(using="shared"):
            await set_local_lock_timeout("shared", 1500)
            for scope in sorted(scopes):
                _ = await execute_raw(
                    """
                    INSERT INTO company_grant_epochs AS e (scope, revision, pending, uncertain)
                    VALUES ($1, 1, 1, FALSE)
                    ON CONFLICT (scope) DO UPDATE SET
                        revision = e.revision + 1, pending = e.pending + 1
                    """,
                    [scope],
                    using="shared",
                )

    @classmethod
    async def end_changes(cls, scopes: Set[str], *, confirmed: bool) -> None:
        # An earlier timed-out HTTP request can still commit after a successful retry.
        # Only readback after draining writers can clear that uncertainty.
        async with atomic(using="shared"):
            await set_local_lock_timeout("shared", 1500)
            for scope in sorted(scopes):
                rows = await execute_raw(
                    """
                    UPDATE company_grant_epochs
                       SET pending = pending - 1,
                           uncertain = uncertain OR NOT $2
                     WHERE scope = $1 AND pending > 0
                    RETURNING revision
                    """,
                    [scope, confirmed],
                    using="shared",
                )
                if len(rows) != 1:
                    raise RuntimeError("Missing pending company grant change")

    @classmethod
    async def active_revision(cls, scope: str, user_id: str) -> int | None:
        """Read only the actor state needed before Check. Provision pre-existing grants once."""
        rows = await execute_raw(
            "SELECT * FROM company_grant_snapshot($1, $2)",
            [scope, user_id],
            using="shared",
        )
        if not rows:
            return None
        row = require_json_object(rows[0], "company grant state")
        version = row["revision"]
        if not isinstance(version, int):
            raise TypeError("Invalid company grant revision")
        if row["pending"] != 0 or row["uncertain"] is not False:
            raise GrantUpdatePending
        return version

    @classmethod
    async def unchanged(cls, scope: str, user_id: str, revision: int, *, lock: bool) -> bool:
        """FOR SHARE serializes a grant commit with both deactivation and epoch changes."""
        if lock and get_active_transaction("shared") is None:
            raise RuntimeError("A company grant lock requires the admission transaction")
        query = """
            SELECT 1 FROM users u, company_grant_epochs e
             WHERE u.user_id = $1 AND u.status = $2::user_status_enum
               AND e.scope = $3 AND e.revision = $4 AND e.pending = 0 AND NOT e.uncertain
        """
        rows = await execute_raw(
            query + (" FOR SHARE OF u, e" if lock else ""),
            [user_id, UserStatus.ACTIVE.value, scope, revision],
            using="shared",
        )
        return len(rows) == 1

    async def confirm_after_drain(
        self, company_id: str, user_id: str, expected_roles: set[str]
    ) -> None:
        """A stopped writer left no ack. Publish only the exact state that was read back."""
        if not self.pending and not self.uncertain:
            raise ValueError("No outstanding company permission change")
        async with atomic(using="shared"):
            await set_local_lock_timeout("shared", 1500)
            actor = await User.objects.filter(user_id=user_id).for_update().get_or_none()
            if actor is None or set(actor.companies.get(company_id, ())) != expected_roles:
                raise ValueError("User membership differs from company roster")
            current = await type(self).objects.filter(scope=self.scope).for_update().get()
            if (current.revision, current.pending, current.uncertain) != (
                self.revision,
                self.pending,
                self.uncertain,
            ):
                raise ValueError("Company grant changed during reconciliation")
            company = await Company.lock_by_id(company_id)
            if set(company.members.get(user_id, ())) != expected_roles:
                raise ValueError("Company roster changed during reconciliation")
            current.revision += 1
            current.pending = 0
            current.uncertain = False
            _ = await current.save(update_fields=["revision", "pending", "uncertain"])
