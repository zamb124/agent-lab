"""One revocable group audience on the current company assistant revision."""

from datetime import datetime
from typing import ClassVar, Self

from oxyde import Field, Index

from core.models.platform_model import CompanyScopedModel, instant_field


class AssistantPublication(CompanyScopedModel):
    __database_alias__: ClassVar[str | None] = "flows"

    class Meta:
        is_table: bool = True
        table_name: str = "assistant_publications"
        indexes: list[Index] = [Index(["company_id", "flow_id"], unique=True)]

    publication_id: str = Field(db_pk=True)
    flow_id: str = Field()
    version: str = Field()
    group_name: str = Field()
    issuer_user_id: str = Field()
    created_at: datetime = instant_field()

    @classmethod
    async def for_flow(cls, flow_id: str) -> Self | None:
        return await cls.objects.filter(flow_id=flow_id).get_or_none()

    @classmethod
    async def revoke(cls, flow_id: str) -> None:
        if flow_id.startswith("agent_"):
            _ = await cls.objects.filter(flow_id=flow_id).delete()
