"""Stable project membership, independent of the workflow ledger and agent variables."""

import json
from typing import ClassVar, Self
from uuid import uuid4

from oxyde import Field, Index, execute_raw

from apps.flows.src.models.chat_workspace import ChatSessionRow, ChatWorkspacePayload
from core.models.platform_model import CompanyScopedModel
from core.pagination import OffsetPage
from core.request_scope import CompanyScope
from core.types import require_json_object


class ChatProjectSession(CompanyScopedModel):
    __database_alias__: ClassVar[str | None] = "flows"

    class Meta:
        is_table: bool = True
        table_name: str = "chat_project_sessions"
        unique_together: list[tuple[str, str]] = [("company_id", "session_id")]
        indexes: list[Index] = [Index(["company_id", "user_id", "project_id"])]

    project_session_id: str = Field(db_pk=True)
    project_id: str = Field()
    session_id: str = Field()
    user_id: str = Field()

    @classmethod
    async def create(cls, company_id: str, user_id: str, project_id: str, session_id: str) -> Self:
        link = cls(
            project_session_id=str(uuid4()),
            company_id=company_id,
            user_id=user_id,
            project_id=project_id,
            session_id=session_id,
        )
        _ = await cls.objects.create(instance=link)
        return link

    @classmethod
    async def project_for_session(cls, company_id: str, user_id: str, session_id: str) -> str | None:
        # A background claim can run without the UI's current company context.
        rows = await execute_raw(
            """SELECT project_id FROM chat_project_sessions
               WHERE company_id = $1 AND user_id = $2 AND session_id = $3""",
            [company_id, user_id, session_id],
            using="flows",
        )
        return str(require_json_object(rows[0], "membership")["project_id"]) if rows else None

    @classmethod
    async def history_flow_ids(cls, scope: CompanyScope) -> list[str]:
        rows = await execute_raw(
            """SELECT DISTINCT flow_id FROM workflow_instances
               WHERE company_id = $1 AND user_id = $2 AND flow_id IS NOT NULL""",
            [scope.company_id, scope.user_id],
            using="flows",
        )
        return [str(require_json_object(row, "history")["flow_id"]) for row in rows]

    @classmethod
    async def history_by_last_activity_desc(
        cls,
        scope: CompanyScope,
        payload: ChatWorkspacePayload,
        project_id: str | None,
        flow_ids: list[str],
    ) -> OffsetPage[ChatSessionRow]:
        query = payload.q.strip()
        pattern = query.replace("!", "!!").replace("%", "!%").replace("_", "!_")
        rows = await execute_raw(
            """
            WITH hits AS (
                SELECT a.session_id, a.flow_id, a.task_id, a.created_at, -1 AS ordinal,
                       chat_visible_text(a.task_json) AS body
                FROM a2a_task_projections a
                WHERE $3 <> '' AND a.company_id = $1 AND a.owner_user_id = $2
                  AND a.flow_id IN (SELECT jsonb_array_elements_text($4::text::jsonb))
                  AND lower(chat_visible_text(a.task_json)) LIKE '%' || lower($5) || '%' ESCAPE '!'
                UNION ALL
                SELECT a.session_id, a.flow_id, a.task_id, a.created_at, f.ordinal,
                       chat_artifact_text(f.artifact_json)
                FROM a2a_task_projections a JOIN a2a_artifact_projections f USING (company_id, task_id)
                WHERE $3 <> '' AND a.company_id = $1 AND a.owner_user_id = $2
                  AND a.flow_id IN (SELECT jsonb_array_elements_text($4::text::jsonb))
                  AND lower(chat_artifact_text(f.artifact_json)) LIKE '%' || lower($5) || '%' ESCAPE '!'
            ), matches AS (
                SELECT DISTINCT ON (session_id) session_id, flow_id, task_id,
                       substr(body, greatest(1, strpos(lower(body), lower($3))-40),
                              greatest(150, length($3)+80)) AS snippet
                FROM hits ORDER BY session_id, created_at DESC, task_id DESC, ordinal
            ), page AS (
                SELECT w.session_id, w.context_id, w.flow_id, coalesce(w.flow_branch_id, 'default') AS branch_id,
                       w.user_id, w.updated_at AS last_activity,
                       p.project_id, m.snippet, m.task_id AS match_task_id,
                       count(*) OVER () AS total
                FROM workflow_instances w
                LEFT JOIN chat_project_sessions p ON p.company_id = w.company_id
                     AND p.user_id = w.user_id AND p.session_id = w.session_id
                LEFT JOIN matches m ON m.session_id = w.session_id AND m.flow_id = w.flow_id
                WHERE w.company_id = $1 AND w.user_id = $2
                  AND w.session_id = w.flow_id || ':' || w.context_id
                  AND w.flow_id IN (SELECT jsonb_array_elements_text($4::text::jsonb))
                  AND CASE WHEN $3 <> '' THEN m.session_id IS NOT NULL
                      ELSE p.project_id IS NOT DISTINCT FROM $6::text
                         AND ($6 IS NOT NULL OR coalesce(w.flow_branch_id, 'default') = $7) END
                ORDER BY w.updated_at DESC, w.session_id LIMIT $8 OFFSET $9
            )
            SELECT page.*, coalesce(f.name, page.flow_id) AS flow_name,
                   (SELECT left(coalesce(
                       jsonb_path_query_first(task_json,
                           '$.history[*] ? (@.role == "ROLE_USER").metadata.scheduled_title') #>> '{}',
                       jsonb_path_query_first(task_json,
                           '$.history[*] ? (@.role == "ROLE_USER").parts[*].text') #>> '{}'), 180)
                    FROM a2a_task_projections a
                    WHERE a.company_id = $1 AND a.owner_user_id = $2
                      AND a.flow_id = page.flow_id AND a.session_id = page.session_id
                    ORDER BY a.created_at, a.task_id LIMIT 1) AS first_message
            FROM page LEFT JOIN flows f ON f.company_id = $1 AND f.flow_id = page.flow_id AND f.is_current
            ORDER BY page.last_activity DESC, page.session_id
            """,
            [
                scope.company_id,
                scope.user_id,
                query,
                json.dumps(flow_ids),
                pattern,
                project_id,
                payload.branch_id,
                payload.limit,
                payload.offset,
            ],
            using="flows",
        )
        items: list[ChatSessionRow] = []
        total = 0
        for row in rows:
            record = require_json_object(row, "session")
            total = int(str(record.pop("total")))
            items.append(ChatSessionRow.model_validate(record))
        return OffsetPage(items=items, total=total, limit=payload.limit, offset=payload.offset)
