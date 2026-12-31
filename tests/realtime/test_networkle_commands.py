"""Live Centrifugo RPC + REST identity для всех NETWORKLE_OPERATIONS.

Hop как у SPA: SESSION JWT → Centrifugo :19000 `platform.event` → bus :9025
→ `POST /networkle/api/internal/realtime/command` → тот же `op_*`.
REST — Granian :9003.
"""

from __future__ import annotations

import re
from contextlib import AsyncExitStack
from dataclasses import dataclass, replace
from datetime import date

import pytest
from httpx2 import AsyncClient

from apps.frontend.di import FrontendDi
from apps.networkle.models.networkle_entity import NetworkleEntity
from apps.networkle.realtime.command_router import NETWORKLE_OPERATIONS
from core.files.checksum import compute_content_checksum_sha256
from core.types import JsonObject
from tests.files.chunked_upload_helpers import chunked_upload_file
from tests.fixtures.auth import seed_principal
from tests.fixtures.networkle_test_setup import (
    ensure_entity_type_in_namespace,
    ensure_networkle_namespace,
)
from tests.fixtures.test_database_env import TEST_NETWORKLE_PORT
from tests.networkle.e2e.attachment_upload_helpers import (
    NETWORKLE_FILES_API_PREFIX,
    networkle_entity_upload_spec_json,
)
from tests.realtime.contracts import (
    CommandResult,
    CommandSession,
    ExpectMode,
    OpCase,
    OperationFactory,
    PayloadStrategy,
    RestMirror,
    create_networkle_template,
    empty_payload,
    error_code,
    event_payload,
    expect_json,
    query_params,
    response_json,
    row_by_marker,
    str_field,
)

_API = "/networkle/api/v1"
_NAMESPACE = "default"
_ORIGIN = f"http://localhost:{TEST_NETWORKLE_PORT}"
_PATH_PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")
_VOLATILE_KEYS = frozenset(
    {
        "entity_id",
        "relationship_id",
        "grant_id",
        "resource_id",
        "color",
        "access_request_id",
        "suggest_id",
        "task_id",
        "taskiq_task_id",
        "work_item_id",
        "work_item",
        "attachment_id",
        "attachment_ids",
        "document_id",
        "file_id",
        "download_url",
        "authorize_url",
        "created_at",
        "updated_at",
        "started_at",
        "completed_at",
        "source_entity_id",
        "target_entity_id",
        "survivor_entity_id",
        "note_id",
        "deleted",
        "progress_pct",
        "stage",
        "source_text_sha256",
        "generated_at",
        "merged_from_entity_id",
        "request_id",
        "trace_id",
        "service",
        "observability",
        "url",
        "s3_key",
        "checksum",
        "file_size",
        "expires_at",
    }
)

@dataclass
class LiveCtx:
    client: AsyncClient
    headers: dict[str, str]
    user2_headers: dict[str, str]
    unique_id: str
    suffix: str
    system_user2_id: str
    marker: str | None = None


def _token(ctx: LiveCtx) -> str:
    return f"{ctx.suffix}-{ctx.unique_id}"


_normalize = CommandResult(_VOLATILE_KEYS).normalize


async def _create_template(ctx: LiveCtx) -> JsonObject:
    body = await create_networkle_template(ctx.client, ctx.headers, _token(ctx))
    ctx.marker = str_field(body, "template_id")
    return body


async def _create_namespace(ctx: LiveCtx, *, name: str | None = None) -> JsonObject:
    template = await _create_template(ctx)
    if name is None:
        name = f"n-{_token(ctx)}"
    response = await ctx.client.post(
        f"{_API}/namespaces",
        headers=ctx.headers,
        json={
            "name": name,
            "description": f"Live ns {ctx.unique_id}-{ctx.suffix}",
            "template_id": str_field(template, "template_id"),
        },
    )
    body = expect_json(response, ok=(201,), label="create_namespace")
    ctx.marker = name
    return body


async def _create_entity(
    ctx: LiveCtx,
    *,
    entity_type: str = "contact",
    name: str | None = None,
    namespace: str = _NAMESPACE,
    description: str | None = None,
    headers: dict[str, str] | None = None,
) -> JsonObject:
    title = name if name is not None else f"Live {entity_type} {ctx.unique_id}-{ctx.suffix}"
    body: JsonObject = {"entity_type": entity_type, "name": title, "namespace": namespace}
    if description is not None:
        body["description"] = description
    response = await ctx.client.post(
        f"{_API}/entities",
        headers=headers if headers is not None else ctx.headers,
        json=body,
    )
    return expect_json(response, ok=(200, 201), label="create_entity")


async def _create_relationship(
    ctx: LiveCtx,
    source_entity_id: str,
    target_entity_id: str,
    *,
    relationship_type: str = "linked",
    namespace: str = _NAMESPACE,
) -> JsonObject:
    response = await ctx.client.post(
        f"{_API}/relationships",
        headers=ctx.headers,
        json={
            "source_entity_id": source_entity_id,
            "target_entity_id": target_entity_id,
            "relationship_type": relationship_type,
            "namespace": namespace,
        },
    )
    return expect_json(response, ok=(200, 201), label="create_relationship")


async def _create_public_grant(ctx: LiveCtx, entity_id: str) -> JsonObject:
    response = await ctx.client.post(
        f"{_API}/grants",
        headers=ctx.headers,
        json={
            "resource_type": "entity",
            "resource_id": entity_id,
            "subject": "public",
        },
    )
    return expect_json(response, ok=(200, 201), label="create_public_grant")


async def _start_knowledge_import(ctx: LiveCtx, namespace: str) -> JsonObject:
    response = await ctx.client.post(
        f"{_API}/tasks/knowledge-import",
        headers=ctx.headers,
        json={
            "namespace": namespace,
            "mode": "notes_only",
            "source_text": f"Live import {ctx.unique_id}-{ctx.suffix}",
        },
    )
    return expect_json(response, ok=(202,), label="knowledge_import")


def _live_file_bytes(ctx: LiveCtx) -> bytes:
    return f"Live networkle file {ctx.unique_id}-{ctx.suffix}\n".encode()


async def _upload_file_id(ctx: LiveCtx, entity: JsonObject) -> str:
    entity_id = str_field(entity, "entity_id")
    entity_type = str_field(entity, "entity_type")
    title = str_field(entity, "name")
    content = _live_file_bytes(ctx)
    uploaded = await chunked_upload_file(
        ctx.client,
        ctx.headers,
        content=content,
        original_name=f"live-{ctx.suffix}.txt",
        content_type="text/plain",
        spec_json=networkle_entity_upload_spec_json(
            entity_id=entity_id,
            entity_type=entity_type,
            entity_title=title,
        ),
        files_api_prefix=NETWORKLE_FILES_API_PREFIX,
    )
    if uploaded.status_code != 200:
        raise AssertionError(f"NETWORKLE file upload failed: {uploaded.status_code} {uploaded.text}")
    return str_field(response_json(uploaded, "file_upload"), "file_id")


async def _setup_offset_page(ctx: LiveCtx) -> JsonObject:
    _ = ctx
    return {"limit": 200, "offset": 0}


async def _setup_namespaces_list(ctx: LiveCtx) -> JsonObject:
    created = await _create_namespace(ctx, name=f"0n-{_token(ctx)}")
    ctx.marker = str_field(created, "name")
    return {"limit": 200, "offset": 0}


async def _setup_namespace_create(ctx: LiveCtx) -> JsonObject:
    template = await _create_template(ctx)
    name = f"n-{_token(ctx)}"
    ctx.marker = name
    return {
        "name": name,
        "description": f"Live create ns {ctx.unique_id}-{ctx.suffix}",
        "template_id": str_field(template, "template_id"),
    }


async def _setup_namespace_ensure(ctx: LiveCtx) -> JsonObject:
    name = f"mem-{_token(ctx)}"
    ctx.marker = name
    return {
        "name": name,
        "description": f"Agent memory {ctx.unique_id}-{ctx.suffix}",
        "template_id": "agent_memory",
    }


async def _ensure_memory_bank(ctx: LiveCtx) -> JsonObject:
    name = f"mem-{_token(ctx)}"
    response = await ctx.client.post(
        f"{_API}/namespaces/ensure",
        headers=ctx.headers,
        json={"name": name, "template_id": "agent_memory"},
    )
    return expect_json(response, ok=(200,), label="memory bank ensure")


async def _setup_memory_policy_get(ctx: LiveCtx) -> JsonObject:
    return {"namespace": str_field(await _ensure_memory_bank(ctx), "name")}


async def _setup_memory_policy(ctx: LiveCtx) -> JsonObject:
    return {**await _setup_memory_policy_get(ctx), "read_only": True}


async def _setup_memory_publish(ctx: LiveCtx) -> JsonObject:
    return {
        "publication_id": f"manual-{_token(ctx).lower()}",
        "revision": 1, "title": "Manual", "description": "Company procedures",
        "manifest": {"articles": [{
            "title": "Order", "text": "Procurement", "source_url": "https://example.org/order",
        }]},
    }


async def _setup_memory_withdraw(ctx: LiveCtx) -> JsonObject:
    publication = await _setup_memory_publish(ctx)
    response = await ctx.client.post(f"{_API}/memory/publish", json=publication, headers=ctx.headers)
    if response.status_code != 200:
        raise AssertionError(f"publish failed: {response.text}")
    return {"publication_id": publication["publication_id"], "revision": publication["revision"]}


async def _setup_memory_catalog(ctx: LiveCtx) -> JsonObject:
    _ = await _ensure_memory_bank(ctx)
    return {}


async def _setup_memory_read(ctx: LiveCtx) -> JsonObject:
    return {**await _setup_memory_withdraw(ctx), "query": "Procurement"}


async def _setup_memory_import(ctx: LiveCtx) -> JsonObject:
    bank = await _ensure_memory_bank(ctx)
    file_id = await _upload_file_id(ctx, await _create_entity(ctx))
    content = _live_file_bytes(ctx)
    return {
        "namespace": str_field(bank, "name"),
        "selections": [{
            "subject": "Review",
            "ref": {"file_id": file_id, "checksum": compute_content_checksum_sha256(content), "page_end": 0},
            "start": 0, "end": 4,
        }],
    }


async def _setup_memory_retain(ctx: LiveCtx) -> JsonObject:
    created = await _ensure_memory_bank(ctx)
    return {
        "namespace": str_field(created, "name"),
        "content": f"Live retain {ctx.unique_id}-{ctx.suffix}",
        "idempotency_key": f"live-retain-{ctx.unique_id}-{ctx.suffix}",
    }


async def _setup_memory_recall(ctx: LiveCtx) -> JsonObject:
    created = await _ensure_memory_bank(ctx)
    namespace = str_field(created, "name")
    marker = f"livefact{ctx.unique_id}"
    ctx.marker = marker
    fact = await ctx.client.post(
        f"{_API}/entities",
        headers=ctx.headers,
        json={
            "entity_type": "fact",
            "namespace": namespace,
            "name": marker,
            "description": f"Факт с маркером {marker} про живой recall",
            "attributes": {"kind": "world"},
        },
    )
    if fact.status_code != 200:
        raise AssertionError(f"memory fact seed failed: {fact.text}")
    return {
        "namespace": namespace,
        "read_scope": "bank",
        "query": marker,
    }


async def _setup_namespaces_reflect(ctx: LiveCtx) -> JsonObject:
    created = await _create_namespace(ctx)
    return {
        "namespace": str_field(created, "name"),
        "query": f"Что известно о пространстве {ctx.unique_id}?",
    }


async def _setup_namespace_update(ctx: LiveCtx) -> JsonObject:
    created = await _create_namespace(ctx)
    return {
        "name": str_field(created, "name"),
        "description": f"Live ns updated {ctx.unique_id}-{ctx.suffix}",
    }


async def _setup_namespace_name(ctx: LiveCtx) -> JsonObject:
    created = await _create_namespace(ctx)
    return {"name": str_field(created, "name")}


async def _setup_namespace_name_payload(ctx: LiveCtx) -> JsonObject:
    created = await _create_namespace(ctx)
    return {"namespace": str_field(created, "name")}


async def _setup_templates_list(ctx: LiveCtx) -> JsonObject:
    created = await _create_template(ctx)
    ctx.marker = str_field(created, "template_id")
    return {"limit": 200, "offset": 0}


async def _setup_template_item(ctx: LiveCtx) -> JsonObject:
    created = await _create_template(ctx)
    return {"template_id": str_field(created, "template_id")}


async def _setup_template_create(ctx: LiveCtx) -> JsonObject:
    template_id = f"tmpl-{_token(ctx)}"
    ctx.marker = template_id
    return {"template_id": template_id, "name": f"Live tmpl create {ctx.unique_id}-{ctx.suffix}"}


async def _setup_template_update(ctx: LiveCtx) -> JsonObject:
    created = await _create_template(ctx)
    return {
        "template_id": str_field(created, "template_id"),
        "name": f"Live tmpl done {ctx.unique_id}-{ctx.suffix}",
    }


async def _setup_template_type_upsert(ctx: LiveCtx) -> JsonObject:
    created = await _create_template(ctx)
    type_id = f"t-{_token(ctx)}"
    return {
        "template_id": str_field(created, "template_id"),
        "type_id": type_id,
        "name": f"Live type {ctx.unique_id}-{ctx.suffix}",
        "required_fields": {},
        "optional_fields": {},
        "namespace_ids": [],
    }


async def _setup_template_type_remove(ctx: LiveCtx) -> JsonObject:
    created = await _create_template(ctx)
    template_id = str_field(created, "template_id")
    for type_id, name in (("note", "Note"), ("task", "Task")):
        seed = await ctx.client.post(
            f"{_API}/namespaces/templates/{template_id}/types",
            headers=ctx.headers,
            json={
                "type_id": type_id,
                "name": name,
                "required_fields": {},
                "optional_fields": {},
                "namespace_ids": [],
            },
        )
        _ = expect_json(seed, ok=(200, 201), label=f"template_type_seed_{type_id}")
    type_id = f"t-{_token(ctx)}"
    upsert = await ctx.client.post(
        f"{_API}/namespaces/templates/{template_id}/types",
        headers=ctx.headers,
        json={
            "type_id": type_id,
            "name": f"Live drop type {ctx.unique_id}-{ctx.suffix}",
            "required_fields": {},
            "optional_fields": {},
            "namespace_ids": [],
        },
    )
    _ = expect_json(upsert, ok=(201,), label="template_type_upsert")
    return {"template_id": template_id, "type_id": type_id}


async def _setup_entity_types_list(ctx: LiveCtx) -> JsonObject:
    payload = await _setup_entity_type_create(ctx)
    created = await ctx.client.post(f"{_API}/entity-types", headers=ctx.headers, json=payload)
    body = expect_json(created, ok=(200, 201), label="entity_type_create")
    ctx.marker = str_field(body, "type_id")
    return {"namespace": str_field(body, "namespace"), "limit": 200, "offset": 0}


async def _setup_entity_type_item(ctx: LiveCtx) -> JsonObject:
    _ = ctx
    return {"type_id": "contact", "namespace": _NAMESPACE}


async def _setup_entity_type_create(ctx: LiveCtx) -> JsonObject:
    created = await _create_namespace(ctx)
    type_id = f"t-{_token(ctx)}"
    return {
        "type_id": type_id,
        "namespace": str_field(created, "name"),
        "name": f"Live et {ctx.unique_id}-{ctx.suffix}",
    }


async def _setup_entity_type_update(ctx: LiveCtx) -> JsonObject:
    payload = await _setup_entity_type_create(ctx)
    created = await ctx.client.post(f"{_API}/entity-types", headers=ctx.headers, json=payload)
    body = expect_json(created, ok=(200, 201), label="entity_type_create")
    return {
        "type_id": str_field(body, "type_id"),
        "namespace": str_field(body, "namespace"),
        "description": f"Live et upd {ctx.unique_id}-{ctx.suffix}",
    }


async def _setup_entity_type_public_fields(ctx: LiveCtx) -> JsonObject:
    payload = await _setup_entity_type_create(ctx)
    created = await ctx.client.post(f"{_API}/entity-types", headers=ctx.headers, json=payload)
    body = expect_json(created, ok=(200, 201), label="entity_type_create")
    return {
        "type_id": str_field(body, "type_id"),
        "namespace": str_field(body, "namespace"),
        "public_fields": ["name"],
    }


async def _setup_grants_list(ctx: LiveCtx) -> JsonObject:
    entity = await _create_entity(ctx)
    entity_id = str_field(entity, "entity_id")
    _ = await _create_public_grant(ctx, entity_id)
    return {
        "resource_type": "entity",
        "resource_id": entity_id,
        "limit": 200,
        "offset": 0,
    }


async def _setup_grants_create(ctx: LiveCtx) -> JsonObject:
    entity = await _create_entity(ctx)
    return {
        "resource_type": "entity",
        "resource_id": str_field(entity, "entity_id"),
        "subject": "public",
    }


async def _setup_grants_item(ctx: LiveCtx) -> JsonObject:
    entity = await _create_entity(ctx)
    grant = await _create_public_grant(ctx, str_field(entity, "entity_id"))
    return {"grant_id": str_field(grant, "grant_id")}


async def _setup_entity_create(ctx: LiveCtx) -> JsonObject:
    return {
        "entity_type": "contact",
        "name": f"Live contact {ctx.unique_id}-{ctx.suffix}",
        "namespace": _NAMESPACE,
    }


async def _setup_entity_id(ctx: LiveCtx) -> JsonObject:
    entity = await _create_entity(ctx)
    return {"entity_id": str_field(entity, "entity_id")}


async def _setup_entity_update(ctx: LiveCtx) -> JsonObject:
    entity = await _create_entity(ctx)
    return {
        "entity_id": str_field(entity, "entity_id"),
        "description": f"Live upd {ctx.unique_id}-{ctx.suffix}",
    }


async def _setup_entity_query(ctx: LiveCtx) -> JsonObject:
    # A single unique token cannot match the shared words in concurrently created contacts.
    entity = await _create_entity(ctx, name=f"contact{ctx.unique_id}")
    return {
        "query": str_field(entity, "name"),
        "search_mode": "text",
        "namespace": _NAMESPACE,
        "limit": 50,
    }


async def _setup_mentions(ctx: LiveCtx) -> JsonObject:
    name = f"Mention{_token(ctx)}"
    entity = await _create_entity(ctx, name=name)
    ctx.marker = str_field(entity, "name")
    return {"text": f"hello @{name}", "namespace": _NAMESPACE}


async def _setup_merge(ctx: LiveCtx) -> JsonObject:
    survivor = await _create_entity(ctx, name=f"Survivor {ctx.unique_id}-{ctx.suffix}")
    source = await _create_entity(ctx, name=f"Source {ctx.unique_id}-{ctx.suffix}")
    return {
        "survivor_entity_id": str_field(survivor, "entity_id"),
        "source_entity_id": str_field(source, "entity_id"),
        "scalar_choices": {"name": "survivor"},
    }


async def _setup_bulk_create(ctx: LiveCtx) -> JsonObject:
    return {
        "items": [
            {
                "entity_type": "contact",
                "name": f"Live bulk {ctx.unique_id}-{ctx.suffix}",
                "namespace": _NAMESPACE,
            }
        ]
    }


async def _setup_bulk_update(ctx: LiveCtx) -> JsonObject:
    entity = await _create_entity(ctx)
    return {
        "items": [
            {
                "entity_id": str_field(entity, "entity_id"),
                "updates": {"description": f"bulk {ctx.unique_id}-{ctx.suffix}"},
            }
        ]
    }


async def _setup_entity_ids(ctx: LiveCtx) -> JsonObject:
    entity = await _create_entity(ctx)
    return {"entity_ids": [str_field(entity, "entity_id")]}


async def _setup_aggregate(ctx: LiveCtx) -> JsonObject:
    _ = await _create_entity(ctx)
    return {"namespace": _NAMESPACE}


async def _setup_entities_export(ctx: LiveCtx) -> JsonObject:
    _ = await _create_entity(ctx)
    return {"namespace": _NAMESPACE, "export_format": "csv", "entity_type": "note", "limit": 50}


async def _setup_company_init(ctx: LiveCtx) -> JsonObject:
    _ = ctx
    return {"company_id": "system"}


async def _setup_overview_graph(ctx: LiveCtx) -> JsonObject:
    entity = await _create_entity(ctx)
    return {"entity_ids": [str_field(entity, "entity_id")], "max_depth": 2}


async def _setup_influence(ctx: LiveCtx) -> JsonObject:
    entity = await _create_entity(ctx)
    return {"entity_id": str_field(entity, "entity_id"), "max_depth": 2}


async def _setup_related(ctx: LiveCtx) -> JsonObject:
    entity = await _create_entity(ctx)
    return {"entity_id": str_field(entity, "entity_id"), "direction": "both"}


async def _setup_note_id(ctx: LiveCtx) -> JsonObject:
    note = await _create_entity(
        ctx,
        entity_type="note",
        name=f"Live note {ctx.unique_id}-{ctx.suffix}",
        description=f"Live note body {ctx.unique_id}-{ctx.suffix}",
    )
    return {"note_id": str_field(note, "entity_id")}


async def _setup_exclusive_related(ctx: LiveCtx) -> JsonObject:
    note = await _create_entity(
        ctx,
        entity_type="note",
        name=f"Live excl {ctx.unique_id}-{ctx.suffix}",
    )
    return {"entity_id": str_field(note, "entity_id")}


async def _setup_draft_save(ctx: LiveCtx) -> JsonObject:
    note = await _setup_note_id(ctx)
    return {**note, "expected_version": 0}


async def _setup_analyze(ctx: LiveCtx) -> JsonObject:
    note = await _setup_note_id(ctx)
    source = await NetworkleEntity.get(str_field(note, "note_id"))
    assert source is not None
    ctx.marker = source.analysis_revision()
    return {"note_id": note["note_id"], "mode": "analyze", "include_attachments": False}


async def _setup_path(ctx: LiveCtx) -> JsonObject:
    left = await _create_entity(ctx, name=f"Path A {ctx.unique_id}-{ctx.suffix}")
    right = await _create_entity(ctx, name=f"Path B {ctx.unique_id}-{ctx.suffix}")
    _ = await _create_relationship(
        ctx, str_field(left, "entity_id"), str_field(right, "entity_id")
    )
    return {
        "source_entity_id": str_field(left, "entity_id"),
        "target_entity_id": str_field(right, "entity_id"),
        "max_depth": 5,
        "namespace": _NAMESPACE,
    }


async def _setup_relationships_list(ctx: LiveCtx) -> JsonObject:
    left = await _create_entity(ctx, name=f"Rel A {ctx.unique_id}-{ctx.suffix}")
    right = await _create_entity(ctx, name=f"Rel B {ctx.unique_id}-{ctx.suffix}")
    rel = await _create_relationship(
        ctx, str_field(left, "entity_id"), str_field(right, "entity_id")
    )
    ctx.marker = str_field(rel, "relationship_id")
    return {
        "entity_id": str_field(left, "entity_id"),
        "namespace": _NAMESPACE,
        "limit": 200,
    }


async def _setup_relationship_item(ctx: LiveCtx) -> JsonObject:
    left = await _create_entity(ctx, name=f"Rel get A {ctx.unique_id}-{ctx.suffix}")
    right = await _create_entity(ctx, name=f"Rel get B {ctx.unique_id}-{ctx.suffix}")
    rel = await _create_relationship(
        ctx, str_field(left, "entity_id"), str_field(right, "entity_id")
    )
    return {"relationship_id": str_field(rel, "relationship_id")}


async def _setup_relationship_create(ctx: LiveCtx) -> JsonObject:
    left = await _create_entity(ctx, name=f"Rel c A {ctx.unique_id}-{ctx.suffix}")
    right = await _create_entity(ctx, name=f"Rel c B {ctx.unique_id}-{ctx.suffix}")
    return {
        "source_entity_id": str_field(left, "entity_id"),
        "target_entity_id": str_field(right, "entity_id"),
        "relationship_type": "linked",
        "namespace": _NAMESPACE,
    }


async def _setup_rel_type_create(ctx: LiveCtx) -> JsonObject:
    type_id = f"rel-{_token(ctx)}"
    return {"type_id": type_id, "name": f"Live rel {ctx.unique_id}-{ctx.suffix}"}


async def _setup_suggests_list(ctx: LiveCtx) -> JsonObject:
    created = await _create_namespace(ctx)
    return {
        "namespace": str_field(created, "name"),
        "status": "pending",
        "limit": 50,
        "offset": 0,
    }


async def _setup_suggest_missing(ctx: LiveCtx) -> JsonObject:
    created = await _create_namespace(ctx)
    return {
        "namespace": str_field(created, "name"),
        "suggest_id": f"sug_missing_{ctx.unique_id}_{ctx.suffix}",
    }


async def _setup_access_list(ctx: LiveCtx) -> JsonObject:
    _ = await _setup_access_item(ctx)
    return {"limit": 100, "offset": 0}


async def _setup_access_create(ctx: LiveCtx) -> JsonObject:
    entity = await _create_entity(
        ctx,
        name=f"Access tgt {ctx.unique_id}-{ctx.suffix}",
        headers=ctx.user2_headers,
    )
    return {
        "resource_type": "entity",
        "resource_id": str_field(entity, "entity_id"),
        "message": f"Live access {ctx.unique_id}-{ctx.suffix}",
    }


async def _setup_access_item(ctx: LiveCtx) -> JsonObject:
    entity = await _create_entity(ctx, name=f"Access own {ctx.unique_id}-{ctx.suffix}")
    created = await ctx.client.post(
        f"{_API}/access-requests",
        headers=ctx.user2_headers,
        json={
            "resource_type": "entity",
            "resource_id": str_field(entity, "entity_id"),
            "message": f"Live ar {ctx.unique_id}-{ctx.suffix}",
        },
    )
    body = expect_json(created, ok=(200, 201), label="access_create")
    return {"access_request_id": str_field(body, "access_request_id")}


async def _setup_access_update(ctx: LiveCtx) -> JsonObject:
    item = await _setup_access_item(ctx)
    return {**item, "status": "rejected"}


async def _setup_daily_summary(ctx: LiveCtx) -> JsonObject:
    _ = ctx
    return {"date": date(2026, 9, 20).isoformat(), "namespace": _NAMESPACE, "force_rebuild": False}


async def _setup_period_summary(ctx: LiveCtx) -> JsonObject:
    _ = ctx
    return {
        "date_from": "2026-09-01",
        "date_to": "2026-09-20",
        "namespace": _NAMESPACE,
        "force_rebuild": False,
    }


async def _setup_daily_summary_start(ctx: LiveCtx) -> JsonObject:
    created = await _create_namespace(ctx)
    return {
        "namespace": str_field(created, "name"),
        "date_str": "2026-09-20",
        "reason": "manual",
    }


async def _setup_period_summary_start(ctx: LiveCtx) -> JsonObject:
    created = await _create_namespace(ctx)
    return {
        "namespace": str_field(created, "name"),
        "date_from": "2026-09-01",
        "date_to": "2026-09-20",
        "reason": "manual",
    }


async def _setup_tasks_list(ctx: LiveCtx) -> JsonObject:
    created = await _create_namespace(ctx)
    namespace = str_field(created, "name")
    task = await _start_knowledge_import(ctx, namespace)
    ctx.marker = str_field(task, "task_id")
    return {"namespace": namespace, "limit": 50, "offset": 0}


async def _setup_task_item(ctx: LiveCtx) -> JsonObject:
    created = await _create_namespace(ctx)
    task = await _start_knowledge_import(ctx, str_field(created, "name"))
    return {"task_id": str_field(task, "task_id")}


async def _setup_task_missing(ctx: LiveCtx) -> JsonObject:
    return {"task_id": f"missing-{ctx.unique_id}"}


async def _setup_knowledge_import(ctx: LiveCtx) -> JsonObject:
    created = await _create_namespace(ctx)
    return {
        "namespace": str_field(created, "name"),
        "mode": "notes_only",
        "source_text": f"Live ki {ctx.unique_id}-{ctx.suffix}",
    }


async def _setup_activity_create(ctx: LiveCtx) -> JsonObject:
    return {
        "title": f"Live activity {ctx.unique_id}-{ctx.suffix}",
        "namespace": _NAMESPACE,
        "priority": "normal",
    }


async def _setup_activity_list(ctx: LiveCtx) -> JsonObject:
    # A concurrent create in the shared namespace can land between the WS and HTTP reads.
    namespace = f"tasks_{ctx.unique_id}"
    await ensure_networkle_namespace(ctx.client, ctx.headers, namespace)
    await ensure_entity_type_in_namespace(ctx.client, ctx.headers, "task", "Задача", namespace)
    payload = await _setup_activity_create(ctx)
    payload["namespace"] = namespace
    response = await ctx.client.post(f"{_API}/activity-tasks", headers=ctx.headers, json=payload)
    _ = expect_json(response, ok=(200, 201), label="create_activity")
    return {"namespace": namespace, "limit": 50, "offset": 0}


async def _setup_attachments_list(ctx: LiveCtx) -> JsonObject:
    entity = await _create_entity(ctx)
    file_id = await _upload_file_id(ctx, entity)
    attach = await ctx.client.post(
        f"{_API}/entities/{str_field(entity, 'entity_id')}/attachments",
        headers=ctx.headers,
        json={"file_id": file_id},
    )
    _ = expect_json(attach, ok=(200, 201), label="attach")
    return {"entity_id": str_field(entity, "entity_id")}


async def _setup_attachments_attach(ctx: LiveCtx) -> JsonObject:
    entity = await _create_entity(ctx)
    file_id = await _upload_file_id(ctx, entity)
    return {"entity_id": str_field(entity, "entity_id"), "file_id": file_id}


async def _setup_attachments_remove(ctx: LiveCtx) -> JsonObject:
    entity = await _create_entity(ctx)
    entity_id = str_field(entity, "entity_id")
    file_id = await _upload_file_id(ctx, entity)
    attach = await ctx.client.post(
        f"{_API}/entities/{entity_id}/attachments",
        headers=ctx.headers,
        json={"file_id": file_id},
    )
    body = expect_json(attach, ok=(200, 201), label="attach")
    attachment_id = body.get("document_id")
    if not isinstance(attachment_id, str) or not attachment_id:
        attachment_id = file_id
    return {"entity_id": entity_id, "attachment_id": attachment_id}


async def _setup_integrations_list(ctx: LiveCtx) -> JsonObject:
    created = await _create_namespace(ctx)
    return {"namespace_name": str_field(created, "name")}


async def _setup_integration_authorize(ctx: LiveCtx) -> JsonObject:
    created = await _create_namespace(ctx)
    return {
        "namespace_name": str_field(created, "name"),
        "provider_id": "amocrm",
        "subdomain": "livenetworkle",
        "return_path": "/networkle/namespaces",
        "return_origin": _ORIGIN,
        "accept_language": "ru",
        "brand_host": f"localhost:{TEST_NETWORKLE_PORT}",
    }


async def _setup_integration_auto_sync(ctx: LiveCtx) -> JsonObject:
    created = await _create_namespace(ctx)
    return {
        "namespace_name": str_field(created, "name"),
        "provider_id": "amocrm",
        "auto_sync_enabled": False,
    }


async def _setup_integration_auto_note(ctx: LiveCtx) -> JsonObject:
    created = await _create_namespace(ctx)
    return {
        "namespace_name": str_field(created, "name"),
        "provider_id": "amocrm",
        "auto_note_ai_analyze": False,
    }


async def _setup_integration_sync(ctx: LiveCtx) -> JsonObject:
    created = await _create_namespace(ctx)
    return {
        "namespace_name": str_field(created, "name"),
        "provider_id": "amocrm",
    }


_op = OperationFactory[LiveCtx]("name")

_CASES: dict[str, OpCase[LiveCtx]] = {
    "networkle/company/init_requested": _op(
        "POST", f"{_API}/internal/company/init", "body_minus_path", _setup_company_init, same=True,
    ),
    "networkle/namespaces/list_requested": _op(
        "GET", f"{_API}/namespaces", "query", _setup_namespaces_list,
        same=True, compare="marker_row", marker_field="name",
    ),
    "networkle/namespaces/create_requested": _op(
        "POST", f"{_API}/namespaces", "body_minus_path", _setup_namespace_create, same=False,
    ),
    "networkle/namespaces/ensure_requested": _op(
        "POST", f"{_API}/namespaces/ensure", "body_minus_path", _setup_namespace_ensure, same=True,
    ),
    "networkle/memory/catalog_requested": _op(
        "POST", f"{_API}/memory/catalog", "body", _setup_memory_catalog, same=True,
    ),
    "networkle/memory/policy_get_requested": _op(
        "POST", f"{_API}/memory/policy/get", "body", _setup_memory_policy_get, same=True,
    ),
    "networkle/memory/policy_requested": _op(
        "POST", f"{_API}/memory/policy", "body", _setup_memory_policy, same=True,
    ),
    "networkle/memory/publish_requested": _op(
        "POST", f"{_API}/memory/publish", "body", _setup_memory_publish, same=False,
    ),
    "networkle/memory/withdraw_requested": _op(
        "POST", f"{_API}/memory/withdraw", "body", _setup_memory_withdraw, same=False,
    ),
    "networkle/memory/read_requested": _op(
        "POST", f"{_API}/memory/read", "body", _setup_memory_read, same=True,
    ),
    "networkle/memory/import_requested": _op(
        "POST", f"{_API}/memory/import", "body_minus_path", _setup_memory_import, same=True,
    ),
    "networkle/memory/retain_requested": _op(
        "POST", f"{_API}/memory/retain", "body_minus_path", _setup_memory_retain, same=False,
    ),
    "networkle/memory/recall_requested": _op(
        "POST", f"{_API}/memory/recall", "body_minus_path", _setup_memory_recall,
        same=True, compare="marker_row", marker_field="name",
    ),
    "networkle/namespaces/reflect_requested": _op(
        "POST", f"{_API}/namespaces/reflect", "body_minus_path", _setup_namespaces_reflect,
        same=True,
    ),
    "networkle/namespaces/update_requested": _op(
        "PUT", f"{_API}/namespaces/{{name}}", "body_minus_path", _setup_namespace_update, same=False,
    ),
    "networkle/namespaces/editability_requested": _op(
        "GET", f"{_API}/namespaces/{{name}}/editability", "none", _setup_namespace_name, same=True,
    ),
    "networkle/namespaces/lara_summary_requested": _op(
        "GET", f"{_API}/namespaces/lara-summary", "query", _setup_namespace_name_payload, same=True,
    ),
    "networkle/templates/list_requested": _op(
        "GET", f"{_API}/namespaces/templates", "query", _setup_templates_list,
        same=True, compare="marker_row", marker_field="template_id",
    ),
    "networkle/templates/item_requested": _op(
        "GET", f"{_API}/namespaces/templates/{{template_id}}", "none", _setup_template_item, same=True,
    ),
    "networkle/templates/create_requested": _op(
        "POST", f"{_API}/namespaces/templates", "body_minus_path", _setup_template_create, same=False,
    ),
    "networkle/templates/update_requested": _op(
        "PUT",
        f"{_API}/namespaces/templates/{{template_id}}",
        "body_minus_path",
        _setup_template_update,
        same=False,
    ),
    "networkle/templates/remove_requested": _op(
        "DELETE",
        f"{_API}/namespaces/templates/{{template_id}}",
        "none",
        _setup_template_item,
        same=False,
    ),
    "networkle/templates/schema_options_requested": _op(
        "GET", f"{_API}/namespaces/templates/schema/options", "none", empty_payload, same=True,
    ),
    "networkle/templates/type_upsert_requested": _op(
        "POST",
        f"{_API}/namespaces/templates/{{template_id}}/types",
        "body_minus_path",
        _setup_template_type_upsert,
        same=False,
    ),
    "networkle/templates/type_remove_requested": _op(
        "DELETE",
        f"{_API}/namespaces/templates/{{template_id}}/types/{{type_id}}",
        "none",
        _setup_template_type_remove,
        same=False,
    ),
    "networkle/entity_types/list_requested": _op(
        "GET", f"{_API}/entity-types", "query", _setup_entity_types_list,
        same=True, compare="marker_row", marker_field="type_id",
    ),
    "networkle/entity_types/item_requested": _op(
        "GET", f"{_API}/entity-types/{{type_id}}", "query", _setup_entity_type_item, same=True,
    ),
    "networkle/entity_types/create_requested": _op(
        "POST", f"{_API}/entity-types", "body_minus_path", _setup_entity_type_create, same=False,
    ),
    "networkle/entity_types/update_requested": _op(
        "PUT",
        f"{_API}/entity-types/{{type_id}}",
        "body_minus_path",
        _setup_entity_type_update,
        same=False,
        query_keys=("namespace",),
    ),
    "networkle/entity_types/public_fields_requested": _op(
        "PUT",
        f"{_API}/entity-types/{{type_id}}/public-fields",
        "body",
        _setup_entity_type_public_fields,
        same=True,
    ),
    "networkle/grants/list_requested": _op(
        "GET", f"{_API}/grants", "query", _setup_grants_list, same=True,
    ),
    "networkle/grants/create_requested": _op(
        "POST", f"{_API}/grants", "body", _setup_grants_create, same=True,
    ),
    "networkle/grants/item_requested": _op(
        "GET", f"{_API}/grants/{{grant_id}}", "none", _setup_grants_item, same=True,
    ),
    "networkle/grants/remove_requested": _op(
        "DELETE", f"{_API}/grants/{{grant_id}}", "none", _setup_grants_item, same=False,
    ),
    "networkle/entities/create_requested": _op(
        "POST", f"{_API}/entities", "body_minus_path", _setup_entity_create, same=False,
    ),
    "networkle/entities/item_requested": _op(
        "GET", f"{_API}/entities/{{entity_id}}", "none", _setup_entity_id, same=True,
    ),
    "networkle/entities/update_requested": _op(
        "PUT", f"{_API}/entities/{{entity_id}}", "body_minus_path", _setup_entity_update, same=False,
    ),
    "networkle/entities/remove_requested": _op(
        "DELETE", f"{_API}/entities/{{entity_id}}", "none", _setup_entity_id, same=False,
    ),
    "networkle/entities/query_requested": _op(
        "POST", f"{_API}/entities/query", "body_minus_path", _setup_entity_query, same=True,
    ),
    "networkle/entities/mentions_search_requested": _op(
        "POST",
        f"{_API}/entities/search/mentions",
        "body_minus_path",
        _setup_mentions,
        same=True,
        compare="marker_row",
        marker_field="name",
    ),
    "networkle/entities/merge_requested": _op(
        "POST", f"{_API}/entities/merge", "body_minus_path", _setup_merge, same=False,
    ),
    "networkle/entities/bulk_create_requested": _op(
        "POST", f"{_API}/entities/bulk", "body_minus_path", _setup_bulk_create, same=False,
    ),
    "networkle/entities/bulk_update_requested": _op(
        "PUT", f"{_API}/entities/bulk", "body_minus_path", _setup_bulk_update, same=False,
    ),
    "networkle/entities/bulk_delete_requested": _op(
        "POST", f"{_API}/entities/bulk-delete", "body_minus_path", _setup_entity_ids, same=False,
    ),
    "networkle/entities/card_requested": _op(
        "GET", f"{_API}/entities/{{entity_id}}/card", "none", _setup_entity_id, same=True,
    ),
    "networkle/entities/aggregate_requested": _op(
        "GET", f"{_API}/entities/aggregate", "query", _setup_aggregate, same=True,
    ),
    "networkle/entities/export_requested": _op(
        "GET", f"{_API}/entities/export", "query", _setup_entities_export, same=True,
    ),
    "networkle/entities/cards_bulk_requested": _op(
        "POST", f"{_API}/entities/cards/bulk", "body_minus_path", _setup_entity_ids, same=True,
    ),
    "networkle/notes/analysis_draft_save_requested": _op(
        "PATCH",
        f"{_API}/entities/notes/{{note_id}}/analysis-draft",
        "body_minus_path",
        _setup_draft_save,
        same=True,
        compare="error_code",
        expect="failed",
    ),
    "networkle/notes/analysis_draft_discard_requested": _op(
        "DELETE",
        f"{_API}/entities/notes/{{note_id}}/analysis-draft",
        "none",
        _setup_note_id,
        same=True,
    ),
    "networkle/notes/analysis_error_dismiss_requested": _op(
        "DELETE",
        f"{_API}/entities/notes/{{note_id}}/analysis-error",
        "none",
        _setup_note_id,
        same=True,
    ),
    "networkle/notes/analysis_draft_repair_requested": _op(
        "POST",
        f"{_API}/entities/notes/{{note_id}}/analysis-draft-repair",
        "none",
        _setup_note_id,
        same=True,
        compare="error_code",
        expect="failed",
    ),
    "networkle/notes/markdown_format_requested": _op(
        "POST",
        f"{_API}/entities/notes/{{note_id}}/format-markdown",
        "none",
        _setup_note_id,
        same=False,
    ),
    "networkle/notes/analyze_requested": _op(
        "POST", f"{_API}/tasks/note-analyze", "body_minus_path", _setup_analyze, same=False,
    ),
    "networkle/entities/person_self_requested": _op(
        "GET", f"{_API}/entities/person-entity/self", "none", empty_payload, same=True,
    ),
    "networkle/entities/timeline_bounds_requested": _op(
        "GET", f"{_API}/entities/timeline/bounds", "query", _setup_namespace_name_payload, same=True,
    ),
    "networkle/entities/overview_graph_requested": _op(
        "POST",
        f"{_API}/entities/overview-graph",
        "body_minus_path",
        _setup_overview_graph,
        same=True,
    ),
    "networkle/entities/influence_graph_requested": _op(
        "GET",
        f"{_API}/entities/{{entity_id}}/influence-graph",
        "query",
        _setup_influence,
        same=True,
    ),
    "networkle/entities/related_requested": _op(
        "GET", f"{_API}/entities/{{entity_id}}/related", "query", _setup_related, same=True,
    ),
    "networkle/entities/relationships_requested": _op(
        "GET",
        f"{_API}/entities/{{entity_id}}/relationships",
        "none",
        _setup_entity_id,
        same=True,
    ),
    "networkle/entities/exclusive_related_requested": _op(
        "GET",
        f"{_API}/entities/{{entity_id}}/exclusive-related",
        "none",
        _setup_exclusive_related,
        same=True,
    ),
    "networkle/relationships/path_requested": _op(
        "GET", f"{_API}/relationships/path/", "query", _setup_path, same=True,
    ),
    "networkle/relationships/list_requested": _op(
        "GET", f"{_API}/relationships", "query", _setup_relationships_list,
        same=True, compare="marker_row", marker_field="relationship_id",
    ),
    "networkle/relationships/item_requested": _op(
        "GET",
        f"{_API}/relationships/{{relationship_id}}",
        "none",
        _setup_relationship_item,
        same=True,
    ),
    "networkle/relationships/create_requested": _op(
        "POST",
        f"{_API}/relationships",
        "body_minus_path",
        _setup_relationship_create,
        same=False,
    ),
    "networkle/relationships/remove_requested": _op(
        "DELETE",
        f"{_API}/relationships/{{relationship_id}}",
        "none",
        _setup_relationship_item,
        same=False,
    ),
    "networkle/relationship_types/list_requested": _op(
        "GET", f"{_API}/relationships/types/", "query", _setup_offset_page, same=True,
    ),
    "networkle/relationship_types/create_requested": _op(
        "POST",
        f"{_API}/relationships/types/",
        "body_minus_path",
        _setup_rel_type_create,
        same=False,
    ),
    "networkle/suggests/list_requested": _op(
        "GET", f"{_API}/namespaces/{{namespace}}/suggests", "query", _setup_suggests_list, same=True,
    ),
    "networkle/suggests/resolve_requested": _op(
        "POST",
        f"{_API}/namespaces/{{namespace}}/suggests/{{suggest_id}}/resolve",
        "none",
        _setup_suggest_missing,
        same=True,
        compare="error_code",
        expect="failed",
    ),
    "networkle/suggests/dismiss_requested": _op(
        "POST",
        f"{_API}/namespaces/{{namespace}}/suggests/{{suggest_id}}/dismiss",
        "none",
        _setup_suggest_missing,
        same=True,
        compare="error_code",
        expect="failed",
    ),
    "networkle/access_requests/list_requested": _op(
        "GET", f"{_API}/access-requests", "query", _setup_access_list, same=True,
    ),
    "networkle/access_requests/create_requested": _op(
        "POST", f"{_API}/access-requests", "body_minus_path", _setup_access_create, same=False,
    ),
    "networkle/access_requests/item_requested": _op(
        "GET",
        f"{_API}/access-requests/{{access_request_id}}",
        "none",
        _setup_access_item,
        same=True,
    ),
    "networkle/access_requests/update_requested": _op(
        "PUT",
        f"{_API}/access-requests/{{access_request_id}}",
        "body_minus_path",
        _setup_access_update,
        same=False,
    ),
    "networkle/entities/daily_summary_requested": _op(
        "POST",
        f"{_API}/entities/daily-summary",
        "body_minus_path",
        _setup_daily_summary,
        same=True,
    ),
    "networkle/entities/period_summary_requested": _op(
        "POST",
        f"{_API}/entities/period-summary",
        "body_minus_path",
        _setup_period_summary,
        same=True,
    ),
    "networkle/tasks/daily_summary_start_requested": _op(
        "POST",
        f"{_API}/tasks/daily-summary",
        "body_minus_path",
        _setup_daily_summary_start,
        same=False,
    ),
    "networkle/tasks/period_summary_start_requested": _op(
        "POST",
        f"{_API}/tasks/period-summary",
        "body_minus_path",
        _setup_period_summary_start,
        same=False,
    ),
    "networkle/tasks/list_requested": _op(
        "GET", f"{_API}/tasks", "query", _setup_tasks_list,
        same=True, compare="marker_row", marker_field="task_id",
    ),
    "networkle/tasks/item_requested": _op(
        "GET", f"{_API}/tasks/{{task_id}}", "none", _setup_task_item, same=True,
    ),
    "networkle/tasks/created_entities_requested": _op(
        "GET",
        f"{_API}/tasks/{{task_id}}/created-entities",
        "none",
        _setup_task_item,
        same=True,
        compare="error_code",
        expect="failed",
    ),
    "networkle/tasks/knowledge_import_start_requested": _op(
        "POST",
        f"{_API}/tasks/knowledge-import",
        "body_minus_path",
        _setup_knowledge_import,
        same=False,
    ),
    "networkle/tasks/review_complete_requested": _op(
        "POST",
        f"{_API}/tasks/{{task_id}}/review-complete",
        "none",
        _setup_task_item,
        same=True,
        compare="error_code",
        expect="failed",
    ),
    "networkle/tasks/cancel_requested": _op(
        "POST", f"{_API}/tasks/{{task_id}}/cancel", "none", _setup_task_item, same=False,
    ),
    "networkle/tasks/rollback_requested": _op(
        "POST",
        f"{_API}/tasks/{{task_id}}/rollback",
        "none",
        _setup_task_missing,
        same=True,
        compare="error_code",
        expect="failed",
    ),
    "networkle/tasks/retry_requested": _op(
        "POST",
        f"{_API}/tasks/{{task_id}}/retry",
        "none",
        _setup_task_item,
        same=True,
        compare="error_code",
        expect="failed",
    ),
    "networkle/activity_tasks/create_requested": _op(
        "POST",
        f"{_API}/activity-tasks",
        "body_minus_path",
        _setup_activity_create,
        same=False,
    ),
    "networkle/activity_tasks/list_requested": _op(
        "GET", f"{_API}/activity-tasks", "query", _setup_activity_list, same=True,
    ),
    "networkle/attachments/list_requested": _op(
        "GET",
        f"{_API}/entities/{{entity_id}}/attachments",
        "none",
        _setup_attachments_list,
        same=True,
    ),
    "networkle/attachments/attach_requested": _op(
        "POST",
        f"{_API}/entities/{{entity_id}}/attachments",
        "body_minus_path",
        _setup_attachments_attach,
        same=False,
    ),
    "networkle/attachments/remove_requested": _op(
        "DELETE",
        f"{_API}/entities/{{entity_id}}/attachments/{{attachment_id}}",
        "none",
        _setup_attachments_remove,
        same=False,
    ),
    "networkle/namespace_integrations/list_requested": _op(
        "GET",
        f"{_API}/namespaces/{{namespace_name}}/integrations",
        "none",
        _setup_integrations_list,
        same=True,
    ),
    "networkle/namespace_integrations/authorize_requested": _op(
        "GET",
        f"{_API}/namespaces/{{namespace_name}}/integrations/{{provider_id}}/authorize",
        "query",
        _setup_integration_authorize,
        same=True,
        compare="error_code",
        expect="failed",
    ),
    "networkle/namespace_integrations/auto_sync_requested": _op(
        "PATCH",
        f"{_API}/namespaces/{{namespace_name}}/integrations/{{provider_id}}/auto-sync",
        "body_minus_path",
        _setup_integration_auto_sync,
        same=True,
    ),
    "networkle/namespace_integrations/auto_note_ai_requested": _op(
        "PATCH",
        f"{_API}/namespaces/{{namespace_name}}/integrations/{{provider_id}}/auto-note-ai-analyze",
        "body_minus_path",
        _setup_integration_auto_note,
        same=True,
    ),
    "networkle/namespace_integrations/sync_requested": _op(
        "POST",
        f"{_API}/namespaces/{{namespace_name}}/integrations/{{provider_id}}/sync",
        "none",
        _setup_integration_sync,
        same=False,
    ),
    "networkle/namespace_integrations/custom_fields_sync_requested": _op(
        "POST",
        f"{_API}/namespaces/{{namespace_name}}/integrations/{{provider_id}}/custom_fields/sync",
        "none",
        _setup_integration_sync,
        same=False,
    ),
}


async def _rest_command(
    *,
    client: AsyncClient,
    headers: dict[str, str],
    rest: RestMirror[PayloadStrategy],
    payload: JsonObject,
    expect: ExpectMode,
) -> JsonObject:
    path_params: dict[str, str] = {}
    for match in _PATH_PLACEHOLDER.finditer(rest.url):
        key = match.group(1)
        path_params[key] = str_field(payload, key)
    url = rest.url.format(**path_params)
    json_body: JsonObject | None = None
    query = None
    query_keys = set(rest.query_keys)
    if rest.strategy == "body":
        json_body = payload
        if query_keys:
            query = query_params(payload, path_params, only=query_keys)
    elif rest.strategy == "body_minus_path":
        body: JsonObject = {
            k: v
            for k, v in payload.items()
            if k not in path_params and k not in query_keys and v is not None
        }
        json_body = body if body else None
        if query_keys:
            query = query_params(payload, path_params, only=query_keys)
    elif rest.strategy == "query":
        query = query_params(payload, path_params)
    elif rest.strategy == "none":
        pass
    else:
        raise AssertionError(f"unknown REST strategy {rest.strategy!r}")
    response = await client.request(
        rest.method,
        url,
        headers=headers,
        json=json_body,
        params=query,
    )
    if expect == "failed":
        return expect_json(
            response,
            ok=(400, 403, 404, 409, 422),
            label=f"REST {rest.method} {url}",
        )
    return expect_json(
        response,
        ok=(200, 201, 202, 204),
        label=f"REST {rest.method} {url}",
    )


def test_every_networkle_operation_has_live_case() -> None:
    missing = sorted(set(NETWORKLE_OPERATIONS) - set(_CASES))
    extra = sorted(set(_CASES) - set(NETWORKLE_OPERATIONS))
    assert not missing, f"нет live-кейса для {missing}"
    assert not extra, f"лишние live-кейсы {extra}"


@pytest.mark.asyncio
@pytest.mark.timeout(60)
@pytest.mark.parametrize("canonical_type", sorted(_CASES))
async def test_networkle_op_ws_rest_identical(
    canonical_type: str,
    networkle_service: None,
    realtime_service: None,
    frontend_service: None,
    networkle_client_http: AsyncClient,
    command_session: CommandSession,
    system_commands: CommandSession,
    command_cleanup: AsyncExitStack,
    frontend_di: FrontendDi,
    auth_headers_system_user2: dict[str, str],
    system_user2_id: str,
    unique_id: str,
) -> None:
    _ = networkle_service, realtime_service, frontend_service
    headers = {
        **command_session.principal.headers,
        "X-Platform-Namespace": _NAMESPACE,
        "Accept-Language": "ru",
    }
    if command_session.principal.company_id != "system":
        initialized = await networkle_client_http.post(
            f"{_API}/internal/company/init",
            headers=headers,
            json={"company_id": command_session.principal.company_id},
        )
        _ = expect_json(initialized, ok=(200,), label="company_init")
    if canonical_type == "networkle/access_requests/list_requested":
        requester = await seed_principal(
            frontend_di,
            unique_id=f"requester-{unique_id}",
            company_id=command_session.principal.company_id,
            roles=["admin"],
        )
        auth_headers_system_user2 = requester.headers
        system_user2_id = requester.user_id
    user2_headers = {
        **auth_headers_system_user2,
        "X-Platform-Namespace": _NAMESPACE,
    }
    case = _CASES[canonical_type]
    ws_ctx = LiveCtx(
        client=networkle_client_http,
        headers=headers,
        user2_headers=user2_headers,
        unique_id=unique_id,
        suffix="ws",
        system_user2_id=system_user2_id,
    )

    def withdraw_after_test(ctx: LiveCtx, payload: JsonObject) -> None:
        edition = {"publication_id": payload["publication_id"], "revision": payload["revision"]}

        async def withdraw() -> None:
            response = await ctx.client.post(f"{_API}/memory/withdraw", headers=ctx.headers, json=edition)
            _ = expect_json(response, ok=(200,), label="withdraw test publication")

        _ = command_cleanup.push_async_callback(withdraw)

    # Publications are global even for a private reader. Keep our edition
    # available to both transports while unrelated publishers come and go.
    if canonical_type == "networkle/memory/catalog_requested":
        publisher = replace(ws_ctx, headers={**headers, **system_commands.principal.headers})
        edition = await _setup_memory_withdraw(publisher)
        withdraw_after_test(publisher, edition)
        ws_ctx.marker = str_field(edition, "publication_id")
    ws_payload = await case.setup(ws_ctx)
    if canonical_type == "networkle/memory/read_requested":
        withdraw_after_test(ws_ctx, ws_payload)
    ws_event = await command_session.send(
        canonical_type=canonical_type,
        payload=ws_payload,
        **({"timeout_sec": 45.0} if canonical_type == "networkle/namespaces/reflect_requested" else {}),
    )
    if case.expect == "succeeded":
        assert str(ws_event["type"]).endswith("_succeeded"), (
            f"WS {canonical_type} вернул {ws_event['type']}: {ws_event.get('payload')}"
        )
    else:
        assert str(ws_event["type"]).endswith("_failed"), (
            f"WS {canonical_type} вернул {ws_event['type']}: {ws_event.get('payload')}"
        )
    if canonical_type == "networkle/memory/publish_requested":
        withdraw_after_test(ws_ctx, ws_payload)
    ws_result = event_payload(ws_event)
    if case.same_resource:
        rest_payload = ws_payload
        rest_marker = ws_ctx.marker
    else:
        rest_ctx = LiveCtx(
            client=networkle_client_http,
            headers=headers,
            user2_headers=user2_headers,
            unique_id=unique_id,
            suffix="rest",
            system_user2_id=system_user2_id,
        )
        rest_payload = await case.setup(rest_ctx)
        rest_marker = rest_ctx.marker
    rest_result = await _rest_command(
        client=networkle_client_http,
        headers=headers,
        rest=case.rest,
        payload=rest_payload,
        expect=case.expect,
    )
    if canonical_type == "networkle/memory/publish_requested":
        withdraw_after_test(ws_ctx, rest_payload)
    if canonical_type == "networkle/notes/analyze_requested":
        # The revision incorporates the note ID. Verify both values against their
        # own sources before comparing the rest of the two independent tasks.
        assert ws_ctx.marker and rest_marker and ws_ctx.marker != rest_marker
        for result, revision in ((ws_result, ws_ctx.marker), (rest_result, rest_marker)):
            task = result["payload"]
            assert isinstance(task, dict) and task.pop("analysis_revision") == revision
    if canonical_type == "networkle/memory/catalog_requested":
        def own_catalog(catalog: JsonObject) -> JsonObject:
            assert ws_ctx.marker is not None
            publication = row_by_marker(catalog, "publication_id", ws_ctx.marker, list_key="publications")
            assert publication["revision"] == 1 and publication["publisher_id"] == "system"
            return {**catalog, "publications": [publication]}

        ws_result, rest_result = own_catalog(ws_result), own_catalog(rest_result)
    if canonical_type in {"networkle/access_requests/list_requested", "networkle/activity_tasks/list_requested"}:
        assert rest_result["total"] == 1
    if canonical_type == "networkle/entities/query_requested":
        assert row_by_marker(rest_result, "name", str_field(ws_payload, "query"))
    if case.compare == "marker_row":
        if rest_marker is None:
            raise AssertionError("marker_row compare requires marker")
        assert _normalize(row_by_marker(ws_result, case.marker_field, rest_marker)) == _normalize(
            row_by_marker(rest_result, case.marker_field, rest_marker)
        ), f"WS != REST row для {canonical_type}"
        return
    if case.compare == "error_code":
        assert error_code(ws_result) == error_code(rest_result), (
            f"WS != REST error_code для {canonical_type}\nWS: {ws_result}\nREST: {rest_result}"
        )
        return
    assert _normalize(ws_result) == _normalize(rest_result), (
        f"WS != REST для {canonical_type}\nWS: {ws_result}\nREST: {rest_result}"
    )
