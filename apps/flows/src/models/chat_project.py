"""Personal chat organization. Device-local paths never belong in the project catalogue."""

from datetime import datetime
from typing import ClassVar, Self
from uuid import uuid4

from oxyde import Field, Index, execute_raw

from apps.flows.src.models.chat_workspace import (
    ArchiveProject,
    ChatProjectInfo,
    MoveChat,
    RenameProject,
)
from core.models.platform_model import CompanyScopedModel, instant_field
from core.request_scope import CompanyScope
from core.utils.time import utcnow


class ChatProject(CompanyScopedModel):
    __database_alias__: ClassVar[str | None] = "flows"

    class Meta:
        is_table: bool = True
        table_name: str = "chat_projects"
        indexes: list[Index] = [Index(["company_id", "user_id", "created_at"])]

    project_id: str = Field(db_pk=True)
    user_id: str = Field()
    name: str = Field(max_length=100)
    created_at: datetime = instant_field()
    revision: int = Field(default=1)
    archived: bool = Field(default=False)

    def info(self) -> ChatProjectInfo:
        return ChatProjectInfo(project_id=self.project_id, name=self.name, revision=self.revision, archived=self.archived)

    @classmethod
    async def create(cls, company_id: str, user_id: str, name: str) -> Self:
        project = cls(
            project_id=str(uuid4()),
            company_id=company_id,
            user_id=user_id,
            name=name,
            created_at=utcnow(),
        )
        _ = await cls.objects.create(instance=project)
        return project

    @classmethod
    async def list_for_user_by_created_at_desc(cls, user_id: str) -> list[Self]:
        return await cls.objects.filter(user_id=user_id).order_by("-created_at", "project_id").all()

    @classmethod
    async def owned(cls, user_id: str, project_id: str) -> bool:
        return await cls.objects.filter(user_id=user_id, project_id=project_id, archived=False).exists()

    @classmethod
    async def change(
        cls, scope: CompanyScope, change: RenameProject | ArchiveProject | MoveChat
    ) -> ChatProjectInfo | None:
        """CAS and membership history in one statement. A running session cannot move."""
        move = change if isinstance(change, MoveChat) else None
        rows = await execute_raw(
            """
            WITH target AS (
                SELECT project_id FROM chat_projects
                WHERE company_id=$1 AND user_id=$2 AND project_id=$3 AND revision=$4
                  AND archived=($5='restore')
                FOR UPDATE
            ), eligible AS (
                SELECT w.session_id FROM workflow_instances w
                JOIN target ON true
                WHERE $5='move' AND w.company_id=$1 AND w.user_id=$2
                  AND w.flow_id=$7 AND w.context_id=$8 AND w.session_id=$7 || ':' || $8
                  AND $3 IS DISTINCT FROM $9::text
                  AND NOT EXISTS (SELECT 1 FROM client_tool_waves v
                      WHERE v.company_id=$1 AND v.session_id=w.session_id AND v.status <> 'closed')
                  AND NOT EXISTS (SELECT 1 FROM a2a_task_projections t
                      WHERE t.company_id=$1 AND t.session_id=w.session_id
                      AND t.task_state IN ('TASK_STATE_SUBMITTED','TASK_STATE_WORKING',
                          'TASK_STATE_INPUT_REQUIRED','TASK_STATE_AUTH_REQUIRED'))
                FOR UPDATE OF w
            ), moved AS (
                UPDATE chat_project_sessions p SET project_id=$3
                FROM eligible e WHERE p.company_id=$1 AND p.user_id=$2 AND p.session_id=e.session_id
                  AND p.project_id=$9
                RETURNING p.session_id
            ), attached AS (
                INSERT INTO chat_project_sessions (project_session_id, company_id, user_id, project_id, session_id)
                SELECT $10,$1,$2,$3,session_id FROM eligible WHERE $9 IS NULL
                ON CONFLICT (company_id,session_id) DO NOTHING RETURNING session_id
            ), membership AS (
                SELECT session_id FROM moved UNION ALL SELECT session_id FROM attached
            ), history AS (
                INSERT INTO chat_project_moves (company_id,user_id,session_id,previous_project_id,project_id)
                SELECT $1,$2,session_id,$9,$3 FROM membership
            )
            UPDATE chat_projects p SET revision=p.revision+1,
                name=coalesce($6::text,p.name), archived=($5='archive')
            FROM target WHERE p.project_id=target.project_id AND p.company_id=$1 AND p.user_id=$2
              AND ($5<>'move' OR EXISTS (SELECT 1 FROM membership))
            RETURNING p.project_id, p.name, p.revision, p.archived
            """,
            [
                scope.company_id, scope.user_id, change.project_id, change.revision, change.action,
                change.name if isinstance(change, RenameProject) else None,
                move.flow_id if move else None, move.context_id if move else None,
                move.previous_project_id if move else None, str(uuid4()),
            ],
            using="flows",
        )
        return ChatProjectInfo.model_validate(rows[0]) if rows else None
