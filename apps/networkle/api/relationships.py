"""
API для работы со связями (relationships).
"""

from typing import Annotated

from fastapi import APIRouter, Query, Response

from apps.networkle.di import Di
from apps.networkle.models.api import (
    RelationshipCreate,
    RelationshipTypeCreate,
)
from apps.networkle.models.graph import ShortestPathResponse
from apps.networkle.models.relationship import Relationship
from apps.networkle.models.relationship_type import RelationshipType
from apps.networkle.realtime.operations import (
    NetworkleOffsetPagePayload,
    NetworkleRelationshipIdPayload,
    NetworkleRelationshipsListPayload,
    NetworkleRelationshipsPathPayload,
    op_relationship_types_create,
    op_relationship_types_list,
    op_relationships_create,
    op_relationships_item,
    op_relationships_list,
    op_relationships_path,
    op_relationships_remove,
)
from core.context import require_context
from core.pagination import CursorPage, OffsetPage
from core.utils.time import UTCInput

router = APIRouter(prefix="/relationships", tags=["Relationships"])


@router.get("", tags=["public"], response_model=CursorPage[Relationship])
async def list_relationships(
    di: Di,
    entity_id: Annotated[
        str | None, Query(description="Фильтр по entity (source или target)")
    ] = None,
    namespace: Annotated[str | None, Query(description="Фильтр по namespace")] = None,
    cursor: Annotated[str | None, Query(description="Cursor для следующей страницы")] = None,
    limit: Annotated[int, Query(ge=1, le=1000, description="Размер страницы")] = 200,
) -> CursorPage[Relationship]:
    return await op_relationships_list(
        NetworkleRelationshipsListPayload(
            entity_id=entity_id,
            namespace=namespace,
            cursor=cursor,
            limit=limit,
        ),
        user=require_context().user,
        di=di,
    )


@router.get("/{relationship_id}", tags=["public"], response_model=Relationship)
async def get_relationship(
    relationship_id: str,
    di: Di,
):
    return await op_relationships_item(
        NetworkleRelationshipIdPayload(relationship_id=relationship_id),
        user=require_context().user,
        di=di,
    )


@router.post("", tags=["public"], response_model=Relationship)
async def create_relationship(
    data: RelationshipCreate,
    di: Di,
):
    return await op_relationships_create(
        data, user=require_context().user, di=di
    )


@router.delete("/{relationship_id}", tags=["public"], status_code=204)
async def delete_relationship(
    relationship_id: str,
    di: Di,
) -> Response:
    await op_relationships_remove(
        NetworkleRelationshipIdPayload(relationship_id=relationship_id),
        user=require_context().user,
        di=di,
    )
    return Response(status_code=204)


@router.get("/types/", response_model=OffsetPage[RelationshipType])
async def list_relationship_types(
    di: Di,
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> OffsetPage[RelationshipType]:
    return await op_relationship_types_list(
        NetworkleOffsetPagePayload(limit=limit, offset=offset),
        user=require_context().user,
        di=di,
    )


@router.post("/types/", response_model=RelationshipType)
async def create_relationship_type(
    data: RelationshipTypeCreate,
    di: Di,
):
    return await op_relationship_types_create(
        data, user=require_context().user, di=di
    )


@router.get("/path/", response_model=ShortestPathResponse)
async def find_shortest_path(
    di: Di,
    source_entity_id: Annotated[str, Query(description="ID начальной сущности")],
    target_entity_id: Annotated[str, Query(description="ID конечной сущности")],
    max_depth: Annotated[int, Query(ge=1, le=20)] = 10,
    created_at_from: Annotated[UTCInput | None, Query()] = None,
    created_at_to: Annotated[UTCInput | None, Query()] = None,
    namespace: Annotated[str | None, Query()] = None,
    include_all_namespaces: Annotated[bool, Query()] = False,
):
    return await op_relationships_path(
        NetworkleRelationshipsPathPayload(
            source_entity_id=source_entity_id,
            target_entity_id=target_entity_id,
            max_depth=max_depth,
            created_at_from=created_at_from,
            created_at_to=created_at_to,
            namespace=namespace,
            include_all_namespaces=include_all_namespaces,
        ),
        user=require_context().user,
        di=di,
    )
