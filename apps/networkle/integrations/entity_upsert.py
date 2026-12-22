"""
Идемпотентный upsert канонической сущности по внешнему ref: (namespace, type, source, record_id).
Возвращает (сущность, created): created True только при первом создании записи.
"""

from __future__ import annotations

import uuid
from datetime import date

from apps.networkle.constants_graph import NOTE_ROOT_ENTITY_TYPE_ID
from apps.networkle.integrations.external_ref import external_ref_now, merge_external_refs
from apps.networkle.models.networkle_entity import (
    NetworkleEntity,
    entity_namespace,
    index_networkle_entity,
)
from apps.networkle.services.networkle_entity_access_service import NetworkleEntityAccessService
from core.rag import BaseRAGProvider
from core.types import JsonObject
from core.utils.time import utcnow


async def upsert_canonical_by_external_ref(
    *,
    rag: BaseRAGProvider,
    entity_access: NetworkleEntityAccessService,
    namespace: str,
    company_id: str,
    user_id: str,
    entity_type: str,
    source_id: str,
    record_id: str,
    name: str,
    patch_attributes: JsonObject,
    account_key: str | None = None,
    raw_version: str | None = None,
    description: str | None = None,
    note_date: date | None = None,
) -> tuple[NetworkleEntity, bool]:
    rid = str(record_id).strip()
    if not rid:
        raise ValueError("record_id is required")
    if "external_refs" in patch_attributes:
        raise ValueError("patch_attributes must not contain external_refs")

    ref = external_ref_now(record_id=rid, account_key=account_key, raw_version=raw_version)

    existing_list = await NetworkleEntity.list_by_namespace_entity_type_and_external_ref(
        company_id=company_id,
        namespace=namespace,
        entity_type=entity_type,
        source_id=source_id,
        record_id=rid,
    )
    if len(existing_list) > 1:
        raise ValueError(
            f"Multiple entities for ref {source_id}/{rid} in {namespace}/{entity_type}"
        )

    if existing_list:
        ent = existing_list[0]
        base_attrs = dict(ent.attributes) if ent.attributes else {}
        merged_attrs = merge_external_refs(base_attrs, source_id=source_id, ref=ref)
        for key, value in patch_attributes.items():
            merged_attrs[key] = value
        ent.name = name
        ent.attributes = merged_attrs
        ent.namespace = namespace
        ent.updated_at = utcnow()
        if description is not None:
            ent.description = description
        if note_date is not None:
            ent.note_date = note_date
        elif entity_type == NOTE_ROOT_ENTITY_TYPE_ID and ent.note_date is None:
            ent.note_date = utcnow().date()
        updated = await NetworkleEntity.update_loaded(ent)
        await index_networkle_entity(rag, updated, replace=True)
        return updated, False

    initial_attrs = merge_external_refs({}, source_id=source_id, ref=ref)
    for key, value in patch_attributes.items():
        initial_attrs[key] = value
    effective_note_date = note_date
    if entity_type == NOTE_ROOT_ENTITY_TYPE_ID and effective_note_date is None:
        effective_note_date = utcnow().date()
    ent = NetworkleEntity(
        entity_id=uuid.uuid4().hex,
        company_id=company_id,
        namespace=namespace,
        entity_type=entity_type,
        name=name,
        description=description,
        attributes=initial_attrs,
        tags=[],
        user_id=user_id,
        note_date=effective_note_date,
    )
    created = await NetworkleEntity.create(ent)
    await index_networkle_entity(rag, created, replace=False)
    try:
        await entity_access.sync_entity_created(created)
    except Exception:
        removed = await NetworkleEntity.delete_returning(created.entity_id)
        if removed is not None:
            _ = await rag.delete_document(entity_namespace(removed), removed.entity_id)
        raise
    return created, True
