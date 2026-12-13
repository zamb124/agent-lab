"""Personal chat organization. Device-local paths never belong in the project catalogue."""

from datetime import datetime
from typing import ClassVar, Self
from uuid import uuid4

from oxyde import Field, Index

from core.models.platform_model import CompanyScopedModel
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
    created_at: datetime = Field()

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
        return await cls.objects.filter(user_id=user_id, project_id=project_id).exists()
