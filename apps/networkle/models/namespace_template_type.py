"""Тип внутри шаблона пространства NetWorkle."""

from __future__ import annotations

from datetime import datetime
from typing import ClassVar, Self
from uuid import uuid4

from oxyde import Field as DbField
from oxyde import Index
from oxyde.exceptions import UniqueViolationError

from apps.networkle.system_templates import EntityTypeTemplate
from core.models.platform_model import PlatformModel, instant_field
from core.types import JsonObject
from core.utils.time import utcnow


class NamespaceTemplateType(PlatformModel):
    """Строка ``namespace_template_types``."""

    __database_alias__: ClassVar[str | None] = "networkle"
    __global_model__: ClassVar[bool] = True

    class Meta:
        is_table: bool = True
        table_name: str = "namespace_template_types"
        indexes: list[Index] = [Index(["template_key", "type_id"], unique=True)]

    entry_id: str = DbField(db_pk=True, max_length=100)
    template_key: str = DbField(max_length=100, db_index=True)
    type_id: str = DbField(max_length=100, db_index=True)
    name: str = DbField(max_length=200)
    created_at: datetime = instant_field(default_factory=utcnow)
    updated_at: datetime = instant_field(default_factory=utcnow)
    parent_type_id: str | None = DbField(default=None, max_length=100, db_index=True)
    description: str | None = DbField(default=None, db_type="TEXT")
    prompt: str | None = DbField(default=None, db_type="TEXT")
    required_fields: JsonObject = DbField(default_factory=dict, db_type="JSONB")
    optional_fields: JsonObject = DbField(default_factory=dict, db_type="JSONB")
    icon: str | None = DbField(default=None, max_length=50)
    color: str | None = DbField(default=None, max_length=20)
    is_event: bool = DbField(default=False)
    check_duplicates: bool = DbField(default=True)
    weight_coefficient: float = DbField(default=1.0)
    namespace_ids: list[str] = DbField(default_factory=list, db_type="JSONB")
    is_context_anchor: bool = DbField(default=False)
    is_voice_target: bool = DbField(default=False)

    @classmethod
    async def list_for_template_by_type_id_asc(cls, template_key: str) -> list[Self]:
        """Типы шаблона, ORDER BY type_id ASC. Предела нет."""
        return await cls.objects.filter(template_key=template_key).order_by("type_id").all()

    @classmethod
    async def delete_by_template_key(cls, template_key: str) -> int:
        return await cls.objects.filter(template_key=template_key).delete()

    @classmethod
    async def delete_by_template_key_and_type_id(cls, template_key: str, type_id: str) -> int:
        return await cls.objects.filter(template_key=template_key, type_id=type_id).delete()

    @classmethod
    def from_seed(cls, template_key: str, spec: EntityTypeTemplate) -> Self:
        # Явные NULL сохраняют одинаковый набор колонок у всей партии Oxyde.
        return cls(
            entry_id=str(uuid4()),
            template_key=template_key,
            type_id=spec["type_id"],
            name=spec["name"],
            parent_type_id=spec.get("parent_type_id"),
            description=spec.get("description"),
            prompt=spec.get("prompt"),
            required_fields=spec.get("required_fields", {}),
            optional_fields=spec.get("optional_fields", {}),
            icon=spec.get("icon"),
            color=spec.get("color"),
            is_event=spec.get("is_event", False),
            check_duplicates=spec.get("check_duplicates", True),
            weight_coefficient=spec.get("weight_coefficient", 1.0),
            namespace_ids=spec.get("namespace_ids", []),
            is_context_anchor=spec.get("is_context_anchor", False),
            is_voice_target=spec.get("is_voice_target", False),
        )

    @classmethod
    async def upsert_by_template_key_and_type_id(cls, item: Self) -> Self:
        query = cls.objects.filter(template_key=item.template_key, type_id=item.type_id)
        existing = await query.get_or_none()
        if existing is None:
            try:
                return await cls.objects.create(instance=item)
            except UniqueViolationError:
                existing = await query.get_or_none()
                if existing is None:
                    raise
        item.entry_id = existing.entry_id
        item.created_at = existing.created_at
        item.updated_at = utcnow()
        return await item.save(using="networkle")
