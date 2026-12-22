"""Daily limits shared by all application keys in a Router project."""

from datetime import datetime
from decimal import Decimal
from typing import ClassVar, Self
from uuid import uuid4

from oxyde import Field as DbField
from oxyde import Index, execute_raw

from core.models.platform_model import PlatformModel, instant_field, numeric_field, numeric_text
from core.types import require_json_object
from core.utils.time import utcnow


class RouterProjectLimit(PlatformModel):
    __database_alias__: ClassVar[str | None] = "shared"
    __global_model__: ClassVar[bool] = True

    limit_id: str = DbField(db_pk=True)
    company_id: str = DbField()
    project_id: str = DbField()
    revision: int = DbField()
    managed_daily_limit_rub: Decimal | None = numeric_field(default=None)
    byok_daily_requests: int | None = DbField(default=None)
    updated_by: str = DbField()
    updated_at: datetime = instant_field(default_factory=utcnow)

    class Meta:
        is_table: bool = True
        table_name: str = "router_project_limits"
        indexes: list[Index] = [Index(["company_id", "project_id"], unique=True)]

    @classmethod
    async def page_by_project_id_asc(
        cls, company_id: str, limit: int, offset: int, since: datetime, until: datetime,
    ) -> tuple[list[str], int]:
        """Include configured projects, current grants and today’s usage after key revocation."""
        rows = await execute_raw(
            """
            WITH projects AS (
                SELECT project_id FROM router_project_limits WHERE company_id=$1
                UNION
                SELECT k.router_policy ->> 'project_id' FROM api_keys k
                WHERE k.company_id=$1 AND k.router_policy IS NOT NULL
                  AND (NOT k.revoked OR EXISTS (
                      SELECT 1 FROM router_operations o
                      WHERE o.company_id=k.company_id AND o.principal_id=k.key_id
                        AND o.created_at >= $4 AND o.created_at < $5
                  ))
            ), page AS (
                SELECT project_id FROM projects ORDER BY project_id LIMIT $2 OFFSET $3
            )
            SELECT page.project_id, counts.total
            FROM (SELECT count(*) AS total FROM projects) AS counts
            LEFT JOIN page ON TRUE ORDER BY page.project_id
            """,
            [company_id, limit, offset, since, until], using="shared",
        )
        total = require_json_object(rows[0], "project count")["total"]
        if not isinstance(total, int):
            raise TypeError("Invalid Router project count")
        projects: list[str] = []
        for row in rows:
            project = require_json_object(row, "project")["project_id"]
            if project is not None:
                if not isinstance(project, str):
                    raise TypeError("Invalid Router project ID")
                projects.append(project)
        return projects, total

    @classmethod
    async def for_projects(cls, company_id: str, projects: list[str]) -> dict[str, Self]:
        if not projects:
            return {}
        rows = await cls.objects.filter(company_id=company_id, project_id__in=projects).all()
        return {row.project_id: row for row in rows}

    @classmethod
    async def replace_locked(
        cls, company_id: str, project_id: str, actor: str, revision: int,
        managed_daily_limit_rub: Decimal | None, byok_daily_requests: int | None,
    ) -> bool:
        """Caller holds the company lock. A cleared policy retains its revision."""
        if revision:
            return await cls.objects.filter(
                company_id=company_id, project_id=project_id, revision=revision,
            ).update(
                revision=revision + 1,
                managed_daily_limit_rub=numeric_text(managed_daily_limit_rub) if managed_daily_limit_rub is not None else None,
                byok_daily_requests=byok_daily_requests, updated_by=actor, updated_at=utcnow(),
            ) == 1
        if await cls.for_projects(company_id, [project_id]):
            return False
        _ = await cls.objects.create(instance=cls(
            limit_id=str(uuid4()), company_id=company_id, project_id=project_id, revision=1,
            managed_daily_limit_rub=managed_daily_limit_rub, byok_daily_requests=byok_daily_requests,
            updated_by=actor,
        ))
        return True
