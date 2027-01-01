"""HTTP client for NetWorkle API on top of ServiceClient."""

from __future__ import annotations

import asyncio
import json
from typing import Literal
from urllib.parse import quote, urlencode

from core.clients.networkle_models import (
    NetworkleAnalyzeNoteTextArgs,
    NetworkleApplyAnalysisDraftArgs,
    NetworkleCapabilityCreateNoteArgs,
    NetworkleCreateActivityTaskArgs,
    NetworkleCreateEntityArgs,
    NetworkleCreateNoteAndAnalyzeArgs,
    NetworkleCreateRelationshipArgs,
    NetworkleDailySummaryArgs,
    NetworkleDeleteEntityArgs,
    NetworkleDeleteRelationshipArgs,
    NetworkleDiscardAnalysisDraftArgs,
    NetworkleEntityRelatedArgs,
    NetworkleGetEntityArgs,
    NetworkleKnowledgeImportStatusArgs,
    NetworkleListActivityTasksArgs,
    NetworkleListEntityTypesArgs,
    NetworkleListNotesArgs,
    NetworkleListRelationshipsArgs,
    NetworkleListRelationshipTypesArgs,
    NetworkleListSuggestsArgs,
    NetworkleMemoryImportArgs,
    NetworkleMemoryRecallArgs,
    NetworkleMemoryReflectArgs,
    NetworkleMemoryRetainArgs,
    NetworkleMergeEntitiesArgs,
    NetworklePeriodSummaryArgs,
    NetworkleSearchEntitiesArgs,
    NetworkleShortestPathArgs,
    NetworkleSuggestIdArgs,
    NetworkleUpdateEntityArgs,
)
from core.clients.service_client import NAMESPACE_HEADER, ServiceClient
from core.context import resolve_namespace_or_raise
from core.types import JsonObject, JsonValue, require_json_array, require_json_object

_API = "/networkle/api/v1"
_NOTE_ANALYZE_POLL_SEC = 120.0
_NOTE_ANALYZE_SLEEP_SEC = 0.35


class NetworkleClient:
    """REST client for NetWorkle service; namespace from context via X-Platform-Namespace."""

    def __init__(self, service_client: ServiceClient) -> None:
        self._http: ServiceClient = service_client

    def _ns_headers(self, namespace: str | None = None) -> dict[str, str]:
        return {NAMESPACE_HEADER: self._resolve_namespace(namespace)}

    def _resolve_namespace(self, namespace: str | None) -> str:
        if namespace is not None and str(namespace).strip():
            return str(namespace).strip()
        return resolve_namespace_or_raise()

    @staticmethod
    def _as_objects(value: JsonValue, label: str) -> list[JsonObject]:
        items = require_json_array(value, label)
        return [require_json_object(item, f"{label}[{index}]") for index, item in enumerate(items)]

    @staticmethod
    def _compact_entity_hit(raw: JsonObject) -> JsonObject:
        desc = raw.get("description")
        if isinstance(desc, str) and len(desc) > 400:
            desc = desc[:400] + "…"
        return {
            "entity_id": raw.get("entity_id"),
            "name": raw.get("name"),
            "entity_type": raw.get("entity_type"),
            "entity_subtype": raw.get("entity_subtype"),
            "description": desc,
            "namespace": raw.get("namespace"),
        }

    @staticmethod
    def _entity_brief(raw: JsonObject) -> JsonObject:
        return require_json_object(raw, "networkle.entity")

    @staticmethod
    def _suggest_brief(raw: JsonObject) -> JsonObject:
        suggest_id = raw.get("suggest_id")
        if not isinstance(suggest_id, str) or not suggest_id.strip():
            raise ValueError("suggest response missing suggest_id")
        return {
            "suggest_id": suggest_id,
            "suggest_type": raw.get("suggest_type"),
            "status": raw.get("status"),
            "target_entity_ids": raw.get("target_entity_ids"),
            "payload": raw.get("payload"),
        }

    @staticmethod
    def _require_entity_id(entity_id: str | NetworkleGetEntityArgs | NetworkleDeleteEntityArgs) -> str:
        if isinstance(entity_id, (NetworkleGetEntityArgs, NetworkleDeleteEntityArgs)):
            value = entity_id.entity_id.strip()
        else:
            value = entity_id.strip()
        if not value:
            raise ValueError("entity_id is required")
        return value

    async def search_entities(
        self,
        query: str | NetworkleSearchEntitiesArgs,
        entity_type: str | None = None,
        entity_subtype: str | None = None,
        namespace: str | None = None,
        limit: int = 100,
    ) -> JsonObject:
        if isinstance(query, NetworkleSearchEntitiesArgs):
            args = query
        else:
            args = NetworkleSearchEntitiesArgs(
                query=query,
                entity_type=entity_type,
                entity_subtype=entity_subtype,
                namespace=namespace,
                limit=limit,
            )
        q = args.query.strip()
        if not q:
            raise ValueError(
                (
                    "Non-empty query is required — a short semantic search string "
                    "(keywords from the user request)."
                )
            )
        ns = self._resolve_namespace(args.namespace)
        payload: JsonObject = {
            "query": q,
            "namespace": ns,
            "search_mode": "hybrid",
            "limit": max(1, min(1000, int(args.limit))),
        }
        if args.entity_type is not None:
            payload["entity_type"] = args.entity_type
        if args.entity_subtype is not None:
            payload["entity_subtype"] = args.entity_subtype

        raw_response = await self._http.post(
            "networkle",
            f"{_API}/entities/query",
            json=payload,
            headers=self._ns_headers(),
        )
        page = require_json_object(raw_response, "networkle.search_entities")
        hits = [
            self._compact_entity_hit(item)
            for item in self._as_objects(page.get("items"), "networkle.search_entities.items")
        ]
        summary = f"Найдено сущностей: {len(hits)}."
        blocks: list[JsonObject] = [{"type": "text", "text": summary}]
        if hits:
            rows: list[JsonObject] = [
                {
                    "entity_id": hit.get("entity_id"),
                    "name": hit.get("name"),
                    "type": hit.get("entity_type"),
                    "subtype": hit.get("entity_subtype"),
                }
                for hit in hits[:20]
            ]
            blocks.append(
                {
                    "type": "table",
                    "title": "Результаты поиска",
                    "columns": [
                        {"key": "name", "label": "Имя"},
                        {"key": "type", "label": "Тип"},
                        {"key": "entity_id", "label": "ID"},
                    ],
                    "rows": rows,
                }
            )
        return {"hits": hits, "blocks": blocks}

    async def ensure_namespace(
        self,
        *,
        name: str,
        template_id: str,
        description: str | None = None,
    ) -> JsonObject:
        clean_name = name.strip()
        clean_template_id = template_id.strip()
        if not clean_name:
            raise ValueError("namespace name is required")
        if not clean_template_id:
            raise ValueError("template_id is required")
        body: JsonObject = {
            "name": clean_name,
            "template_id": clean_template_id,
            "description": description,
        }
        raw = await self._http.post("networkle", f"{_API}/namespaces/ensure", json=body)
        return require_json_object(raw, "networkle.ensure_namespace")

    async def import_memory(self, args: NetworkleMemoryImportArgs) -> JsonObject:
        """Review or commit a batch of verified references in a private bank."""
        raw = await self._http.post(
            "networkle", f"{_API}/memory/import",
            json=require_json_object(args.model_dump(mode="json", exclude_none=True), "networkle.import.args"),
            headers=self._ns_headers(args.namespace),
        )
        return require_json_object(raw, "networkle.memory_import")

    async def memory_retain(self, args: NetworkleMemoryRetainArgs | JsonObject) -> JsonObject:
        """POST /memory/retain. namespace обязателен; клиент ничего не подставляет."""
        body = (
            require_json_object(args.model_dump(mode="json", exclude_none=True), "networkle.retain.args")
            if isinstance(args, NetworkleMemoryRetainArgs)
            else args
        )
        namespace = body.get("namespace")
        if not isinstance(namespace, str) or namespace.strip() == "":
            raise ValueError("memory_retain requires non-empty namespace")
        raw = await self._http.post(
            "networkle",
            f"{_API}/memory/retain",
            json=body,
            headers=self._ns_headers(namespace),
        )
        return require_json_object(raw, "networkle.memory_retain")

    async def reflect_namespace(self, args: NetworkleMemoryReflectArgs | JsonObject) -> JsonObject:
        """POST /namespaces/reflect. namespace обязателен; клиент ничего не подставляет."""
        args = (
            require_json_object(args.model_dump(mode="json", exclude_none=True), "networkle.reflect.args")
            if isinstance(args, NetworkleMemoryReflectArgs)
            else args
        )
        namespace = args.get("namespace")
        if not isinstance(namespace, str) or namespace.strip() == "":
            raise ValueError("reflect_namespace requires non-empty namespace")
        raw = await self._http.post(
            "networkle",
            f"{_API}/namespaces/reflect",
            json=dict(args),
            headers=self._ns_headers(namespace),
        )
        return require_json_object(raw, "networkle.reflect_namespace")

    async def memory_catalog(self) -> JsonObject:
        raw = await self._http.post("networkle", f"{_API}/memory/catalog", json={})
        return require_json_object(raw, "networkle.memory_catalog")

    async def memory_read(self, request: JsonObject) -> JsonObject:
        raw = await self._http.post("networkle", f"{_API}/memory/read", json=request)
        return require_json_object(raw, "networkle.memory.read")

    async def memory_bank_read_only(self, namespace: str) -> bool:
        raw = await self._http.post("networkle", f"{_API}/memory/policy/get", json={"namespace": namespace})
        policy = require_json_object(raw, "networkle.memory.policy")
        value = policy.get("read_only")
        if not isinstance(value, bool):
            raise ValueError("Invalid memory policy")
        return value

    async def memory_recall(self, args: NetworkleMemoryRecallArgs | JsonObject) -> JsonObject:
        """POST /memory/recall. namespace обязателен; клиент ничего не подставляет."""
        body = (
            require_json_object(args.model_dump(mode="json", exclude_none=True), "networkle.recall.args")
            if isinstance(args, NetworkleMemoryRecallArgs)
            else args
        )
        namespace = body.get("namespace")
        if not isinstance(namespace, str) or namespace.strip() == "":
            raise ValueError("memory_recall requires non-empty namespace")
        raw = await self._http.post(
            "networkle",
            f"{_API}/memory/recall",
            json=body,
            headers=self._ns_headers(namespace),
        )
        return require_json_object(raw, "networkle.memory_recall")

    async def create_note(
        self,
        name: str | NetworkleCapabilityCreateNoteArgs,
        description: str = "",
        note_date: str | None = None,
        namespace: str | None = None,
    ) -> JsonObject:
        if isinstance(name, NetworkleCapabilityCreateNoteArgs):
            args = name
        else:
            args = NetworkleCapabilityCreateNoteArgs(
                name=name,
                description=description,
                note_date=note_date,
                namespace=namespace,
            )
        ns = self._resolve_namespace(args.namespace)
        body: JsonObject = {
            "entity_type": "note",
            "namespace": ns,
            "name": args.name.strip(),
            "description": args.description,
        }
        if args.note_date is not None:
            body["note_date"] = args.note_date
        raw = await self._http.post(
            "networkle",
            f"{_API}/entities",
            json=body,
            headers=self._ns_headers(ns),
        )
        entity = self._entity_brief(require_json_object(raw, "networkle.create_note"))
        entity_id = entity.get("entity_id")
        if not isinstance(entity_id, str) or not entity_id.strip():
            raise ValueError("networkle.create_note: response missing entity_id")
        return {
            "entity_id": entity_id,
            "entity": entity,
            "blocks": [
                {
                    "type": "card",
                    "title": entity.get("name") or "Note",
                    "subtitle": entity_id,
                }
            ],
        }

    async def analyze_note_text(
        self,
        note_id: str | NetworkleAnalyzeNoteTextArgs,
        extract_entity_types: list[str] | None = None,
        mentioned_entity_ids: list[str] | None = None,
    ) -> JsonObject:
        if isinstance(note_id, NetworkleAnalyzeNoteTextArgs):
            args = note_id
        else:
            args = NetworkleAnalyzeNoteTextArgs(
                note_id=note_id,
                extract_entity_types=extract_entity_types,
                mentioned_entity_ids=mentioned_entity_ids,
            )
        nid = args.note_id.strip()
        body: JsonObject = {
            "note_id": nid,
            "mode": "analyze",
            "include_attachments": True,
            "check_duplicates": True,
        }
        if args.extract_entity_types is not None:
            body["extract_entity_types"] = list(args.extract_entity_types)
        if args.mentioned_entity_ids is not None:
            body["mentioned_entity_ids"] = list(args.mentioned_entity_ids)
        start_raw = await self._http.post(
            "networkle",
            f"{_API}/tasks/note-analyze",
            json=body,
            headers=self._ns_headers(),
            timeout=60.0,
        )
        start = require_json_object(start_raw, "networkle.note_analyze.start")
        task_id = start.get("task_id")
        if not isinstance(task_id, str) or not task_id.strip():
            raise ValueError("networkle.note_analyze: start response missing task_id")
        return await self._poll_note_analyze_task(
            task_id=task_id.strip(),
            note_id=nid,
            mode="analyze",
        )

    async def create_note_and_analyze(
        self,
        name: str | NetworkleCreateNoteAndAnalyzeArgs,
        description: str = "",
        note_date: str | None = None,
        extract_entity_types: list[str] | None = None,
        mentioned_entity_ids: list[str] | None = None,
        namespace: str | None = None,
    ) -> JsonObject:
        if isinstance(name, NetworkleCreateNoteAndAnalyzeArgs):
            args = name
        else:
            args = NetworkleCreateNoteAndAnalyzeArgs(
                name=name,
                description=description,
                note_date=note_date,
                extract_entity_types=extract_entity_types,
                mentioned_entity_ids=mentioned_entity_ids,
                namespace=namespace,
            )
        created = await self.create_note(
            name=args.name,
            description=args.description,
            note_date=args.note_date,
            namespace=args.namespace,
        )
        entity_id = created.get("entity_id")
        if not isinstance(entity_id, str) or not entity_id.strip():
            raise ValueError("networkle.create_note_and_analyze: missing entity_id after create")
        analyzed = await self.analyze_note_text(
            note_id=entity_id,
            extract_entity_types=args.extract_entity_types,
            mentioned_entity_ids=args.mentioned_entity_ids,
        )
        blocks_out: list[JsonObject] = []
        analyzed_blocks = analyzed.get("blocks")
        if isinstance(analyzed_blocks, list):
            for index, block in enumerate(analyzed_blocks):
                blocks_out.append(
                    require_json_object(block, f"networkle.create_note_and_analyze.blocks[{index}]")
                )
        return {
            "entity_id": entity_id,
            "entity": created.get("entity"),
            "analyze": analyzed.get("analyze"),
            "blocks": blocks_out,
        }

    async def get_entity(
        self, entity_id: str | NetworkleGetEntityArgs, *, namespace: str | None = None,
    ) -> JsonObject:
        eid = self._require_entity_id(entity_id)
        raw = await self._http.get(
            "networkle",
            f"{_API}/entities/{quote(eid, safe='')}",
            headers=self._ns_headers(namespace),
        )
        entity = self._entity_brief(require_json_object(raw, "networkle.get_entity"))
        blocks: list[JsonObject] = [
            {
                "type": "card",
                "title": entity.get("name") or eid,
                "subtitle": entity.get("entity_type"),
            }
        ]
        return {"entity": entity, "blocks": blocks}

    async def create_entity(
        self,
        entity_type: str | NetworkleCreateEntityArgs,
        name: str = "",
        entity_subtype: str | None = None,
        namespace: str | None = None,
        description: str | None = None,
        attributes: JsonObject | None = None,
        tags: list[str] | None = None,
    ) -> JsonObject:
        if isinstance(entity_type, NetworkleCreateEntityArgs):
            args = entity_type
        else:
            args = NetworkleCreateEntityArgs(
                entity_type=entity_type,
                name=name,
                entity_subtype=entity_subtype,
                namespace=namespace,
                description=description,
                attributes=attributes,
                tags=tags,
            )
        ns = self._resolve_namespace(args.namespace)
        body: JsonObject = {
            "entity_type": args.entity_type.strip(),
            "name": args.name.strip(),
            "namespace": ns,
        }
        if args.entity_subtype is not None and args.entity_subtype.strip():
            body["entity_subtype"] = args.entity_subtype.strip()
        if args.description is not None and args.description.strip():
            body["description"] = args.description.strip()
        if args.attributes is not None:
            body["attributes"] = args.attributes
        if args.tags is not None:
            body["tags"] = list(args.tags)
        raw = await self._http.post(
            "networkle",
            f"{_API}/entities",
            json=body,
            headers=self._ns_headers(ns),
        )
        entity = self._entity_brief(require_json_object(raw, "networkle.create_entity"))
        entity_id = entity.get("entity_id")
        blocks: list[JsonObject] = [
            {
                "type": "card",
                "title": entity.get("name") or "Entity",
                "subtitle": entity_id,
            }
        ]
        return {"entity": entity, "blocks": blocks}

    async def create_relationship(
        self,
        source_entity_id: str | NetworkleCreateRelationshipArgs,
        target_entity_id: str = "",
        relationship_type: str = "",
        namespace: str | None = None,
        weight: float = 1.0,
        confidence: float = 1.0,
    ) -> JsonObject:
        if isinstance(source_entity_id, NetworkleCreateRelationshipArgs):
            args = source_entity_id
        else:
            args = NetworkleCreateRelationshipArgs(
                source_entity_id=source_entity_id,
                target_entity_id=target_entity_id,
                relationship_type=relationship_type,
                namespace=namespace,
                weight=weight,
                confidence=confidence,
            )
        ns = self._resolve_namespace(args.namespace)
        body: JsonObject = {
            "source_entity_id": args.source_entity_id.strip(),
            "target_entity_id": args.target_entity_id.strip(),
            "relationship_type": args.relationship_type.strip(),
            "namespace": ns,
            "weight": args.weight,
            "confidence": args.confidence,
        }
        raw = await self._http.post(
            "networkle",
            f"{_API}/relationships",
            json=body,
            headers=self._ns_headers(),
        )
        relationship = require_json_object(raw, "networkle.create_relationship")
        rid = relationship.get("relationship_id")
        txt = (
            f"Связь {args.relationship_type.strip()} создана ({rid}): "
            f"{relationship.get('source_entity_id')} → {relationship.get('target_entity_id')}."
        )
        return {
            "relationship": relationship,
            "blocks": [{"type": "text", "text": txt}],
        }

    async def list_entity_types(
        self,
        namespace: str | None | NetworkleListEntityTypesArgs = None,
    ) -> JsonObject:
        if isinstance(namespace, NetworkleListEntityTypesArgs):
            args = namespace
        else:
            args = NetworkleListEntityTypesArgs(namespace=namespace)
        ns = self._resolve_namespace(args.namespace)
        path = f"{_API}/entity-types?namespace={quote(ns, safe='')}"
        raw = await self._http.get("networkle", path, headers=self._ns_headers())
        page = require_json_object(raw, "networkle.list_entity_types")
        items_raw = self._as_objects(page.get("items"), "networkle.list_entity_types.items")
        compact: list[JsonObject] = [
            {
                "type_id": item.get("type_id"),
                "name": item.get("name"),
                "parent_type_id": item.get("parent_type_id"),
            }
            for item in items_raw
        ]
        lines = compact[:80]
        blocks: list[JsonObject] = [
            {
                "type": "table",
                "title": "Типы сущностей",
                "columns": [
                    {"key": "type_id", "label": "type_id"},
                    {"key": "name", "label": "Имя"},
                    {"key": "parent_type_id", "label": "Родитель"},
                ],
                "rows": lines,
            }
        ]
        return {
            "namespace": ns,
            "count": len(compact),
            "items": compact,
            "blocks": blocks,
        }

    async def daily_summary(
        self,
        date: str | NetworkleDailySummaryArgs,
        namespace: str | None = None,
        force_rebuild: bool = False,
    ) -> JsonObject:
        if isinstance(date, NetworkleDailySummaryArgs):
            args = date
        else:
            args = NetworkleDailySummaryArgs(date=date, namespace=namespace, force_rebuild=force_rebuild)
        d_raw = args.date
        body: JsonObject = {"date": d_raw, "force_rebuild": bool(args.force_rebuild)}
        if args.namespace is not None and args.namespace.strip():
            body["namespace"] = args.namespace.strip()
        raw = await self._http.post(
            "networkle",
            f"{_API}/entities/daily-summary",
            json=body,
            headers=self._ns_headers(),
        )
        response = require_json_object(raw, "networkle.daily_summary")
        summary_text = response.get("summary")
        if isinstance(summary_text, str) and summary_text.strip():
            main = summary_text.strip()
        else:
            main = json.dumps(response, ensure_ascii=False)[:2500]
        return {"response": response, "blocks": [{"type": "text", "text": main}]}

    async def update_entity(
        self,
        entity_id: str | NetworkleUpdateEntityArgs,
        name: str | None = None,
        description: str | None = None,
        status: str | None = None,
        entity_type: str | None = None,
        entity_subtype: str | None = None,
        tags: list[str] | None = None,
        note_date: str | None = None,
    ) -> JsonObject:
        if isinstance(entity_id, NetworkleUpdateEntityArgs):
            args = entity_id
        else:
            args = NetworkleUpdateEntityArgs(
                entity_id=entity_id,
                name=name,
                description=description,
                status=status,
                entity_type=entity_type,
                entity_subtype=entity_subtype,
                tags=tags,
                note_date=note_date,
            )
        eid = args.entity_id.strip()
        if not eid:
            raise ValueError("entity_id is required")
        body: JsonObject = {}
        if args.name is not None and args.name.strip():
            body["name"] = args.name.strip()
        if args.description is not None:
            body["description"] = args.description
        if args.status is not None and args.status.strip():
            body["status"] = args.status.strip()
        if args.entity_type is not None and args.entity_type.strip():
            body["entity_type"] = args.entity_type.strip()
        if args.entity_subtype is not None and args.entity_subtype.strip():
            body["entity_subtype"] = args.entity_subtype.strip()
        if args.tags is not None:
            body["tags"] = list(args.tags)
        if args.note_date is not None:
            body["note_date"] = args.note_date
        if not body:
            raise ValueError("networkle_update_entity: at least one field to update is required")
        raw = await self._http.put(
            "networkle",
            f"{_API}/entities/{quote(eid, safe='')}",
            json=body,
            headers=self._ns_headers(),
        )
        entity = self._entity_brief(require_json_object(raw, "networkle.update_entity"))
        return {"entity": entity}

    async def delete_entity(self, entity_id: str | NetworkleDeleteEntityArgs) -> JsonObject:
        eid = self._require_entity_id(entity_id)
        raw = await self._http.delete(
            "networkle",
            f"{_API}/entities/{quote(eid, safe='')}",
            headers=self._ns_headers(),
        )
        if isinstance(raw, dict):
            return {"entity_id": eid, **require_json_object(raw, "networkle.delete_entity")}
        return {"entity_id": eid}

    async def list_notes(
        self,
        date_from: str | NetworkleListNotesArgs,
        date_to: str | None = None,
        namespace: str | None = None,
        query: str | None = None,
        limit: int = 50,
        cursor: str | None = None,
    ) -> JsonObject:
        if isinstance(date_from, NetworkleListNotesArgs):
            args = date_from
        else:
            args = NetworkleListNotesArgs(
                date_from=date_from,
                date_to=date_to,
                namespace=namespace,
                query=query,
                limit=limit,
                cursor=cursor,
            )
        start = args.date_from
        end = args.date_to if args.date_to is not None else start
        ns = self._resolve_namespace(args.namespace)
        if start == end:
            filters: JsonObject = {"field": "note_date", "op": "$eq", "value": start}
        else:
            filters = {
                "$and": [
                    {"field": "note_date", "op": "$gte", "value": start},
                    {"field": "note_date", "op": "$lte", "value": end},
                ]
            }
        body: JsonObject = {
            "entity_type": "note",
            "namespace": ns,
            "filters": filters,
            "limit": args.limit,
            "search_mode": "text"
            if not (args.query and args.query.strip())
            else "hybrid",
        }
        if args.query is not None and args.query.strip():
            body["query"] = args.query.strip()
        if args.cursor is not None and args.cursor.strip():
            body["cursor"] = args.cursor.strip()
        raw = await self._http.post(
            "networkle",
            f"{_API}/entities/query",
            json=body,
            headers=self._ns_headers(),
        )
        page = require_json_object(raw, "networkle.list_notes")
        items: list[JsonObject] = []
        for item in self._as_objects(page.get("items"), "networkle.list_notes.items"):
            note_date = item.get("note_date")
            items.append(
                {
                    "entity_id": item.get("entity_id"),
                    "name": item.get("name"),
                    "note_date": note_date,
                    "entity_subtype": item.get("entity_subtype"),
                    "namespace": item.get("namespace"),
                    "status": item.get("status"),
                }
            )
        return {
            "items": items,
            "next_cursor": page.get("next_cursor"),
            "has_more": page.get("has_more"),
            "count": len(items),
            "date_from": start,
            "date_to": end,
            "namespace": ns,
        }

    async def apply_analysis_draft(
        self,
        note_id: str | NetworkleApplyAnalysisDraftArgs,
    ) -> JsonObject:
        if isinstance(note_id, NetworkleApplyAnalysisDraftArgs):
            nid = note_id.note_id.strip()
        else:
            nid = note_id.strip()
        if not nid:
            raise ValueError("note_id is required")
        body: JsonObject = {"note_id": nid, "mode": "apply"}
        start_raw = await self._http.post(
            "networkle",
            f"{_API}/tasks/note-analyze",
            json=body,
            headers=self._ns_headers(),
            timeout=60.0,
        )
        start = require_json_object(start_raw, "networkle.apply_analysis_draft.start")
        task_id = start.get("task_id")
        if not isinstance(task_id, str) or not task_id.strip():
            raise ValueError("networkle.apply_analysis_draft: start response missing task_id")
        return await self._poll_note_analyze_task(
            task_id=task_id.strip(),
            note_id=nid,
            mode="apply",
        )

    async def discard_analysis_draft(
        self,
        note_id: str | NetworkleDiscardAnalysisDraftArgs,
    ) -> JsonObject:
        if isinstance(note_id, NetworkleDiscardAnalysisDraftArgs):
            nid = note_id.note_id.strip()
        else:
            nid = note_id.strip()
        if not nid:
            raise ValueError("note_id is required")
        _ = await self._http.delete(
            "networkle",
            f"{_API}/entities/notes/{quote(nid, safe='')}/analysis-draft",
            headers=self._ns_headers(),
        )
        return {"note_id": nid, "status": "draft_discarded"}

    async def merge_entities(self, args: NetworkleMergeEntitiesArgs) -> JsonObject:
        raw = await self._http.post(
            "networkle",
            f"{_API}/entities/merge",
            json=require_json_object(args.model_dump(mode="json"), "networkle.merge_entities.args"),
            headers=self._ns_headers(),
        )
        merge = require_json_object(raw, "networkle.merge_entities")
        return {"merge": merge}

    async def period_summary(
        self,
        date_from: str | NetworklePeriodSummaryArgs,
        date_to: str = "",
        namespace: str | None = None,
        force_rebuild: bool = False,
    ) -> JsonObject:
        if isinstance(date_from, NetworklePeriodSummaryArgs):
            args = date_from
        else:
            args = NetworklePeriodSummaryArgs(
                date_from=date_from,
                date_to=date_to,
                namespace=namespace,
                force_rebuild=force_rebuild,
            )
        start = args.date_from
        end = args.date_to
        body: JsonObject = {
            "date_from": start,
            "date_to": end,
            "force_rebuild": bool(args.force_rebuild),
        }
        if args.namespace is not None and args.namespace.strip():
            body["namespace"] = args.namespace.strip()
        raw = await self._http.post(
            "networkle",
            f"{_API}/entities/period-summary",
            json=body,
            headers=self._ns_headers(),
        )
        response = require_json_object(raw, "networkle.period_summary")
        summary_text = response.get("summary")
        if isinstance(summary_text, str) and summary_text.strip():
            main = summary_text.strip()
        else:
            main = json.dumps(response, ensure_ascii=False)[:2500]
        return {"response": response, "blocks": [{"type": "text", "text": main}]}

    async def create_activity_task(
        self,
        title: str | NetworkleCreateActivityTaskArgs,
        description: str | None = None,
        namespace: str | None = None,
        entity_subtype: str | None = None,
        priority: str | None = None,
        due_date: str | None = None,
        assignees: list[str] | None = None,
        tags: list[str] | None = None,
    ) -> JsonObject:
        if isinstance(title, NetworkleCreateActivityTaskArgs):
            args = title
        else:
            args = NetworkleCreateActivityTaskArgs(
                title=title,
                description=description,
                namespace=namespace,
                entity_subtype=entity_subtype,
                priority=priority,
                due_date=due_date,
                assignees=assignees,
                tags=tags,
            )
        ns = self._resolve_namespace(args.namespace)
        body: JsonObject = {"title": args.title.strip(), "namespace": ns}
        if args.description is not None and args.description.strip():
            body["description"] = args.description.strip()
        if args.entity_subtype is not None and args.entity_subtype.strip():
            body["entity_subtype"] = args.entity_subtype.strip()
        if args.priority is not None and args.priority.strip():
            body["priority"] = args.priority.strip()
        if args.due_date is not None:
            body["due_date"] = args.due_date
        if args.assignees is not None:
            body["assignees"] = list(args.assignees)
        if args.tags is not None:
            body["tags"] = list(args.tags)
        raw = await self._http.post(
            "networkle",
            f"{_API}/activity-tasks",
            json=body,
            headers=self._ns_headers(),
        )
        payload = require_json_object(raw, "networkle.create_activity_task")
        entity_raw = payload.get("entity")
        work_raw = payload.get("work_item")
        if not isinstance(entity_raw, dict) or not isinstance(work_raw, dict):
            raise ValueError("networkle_create_activity_task: invalid response shape")
        entity = require_json_object(entity_raw, "networkle.activity.entity")
        work_item = require_json_object(work_raw, "networkle.activity.work_item")
        entity_id = entity.get("entity_id")
        work_item_id = work_item.get("work_item_id")
        if not isinstance(entity_id, str) or not entity_id.strip():
            raise ValueError("networkle_create_activity_task: missing entity_id")
        if not isinstance(work_item_id, str) or not work_item_id.strip():
            raise ValueError("networkle_create_activity_task: missing work_item_id")
        return {
            "entity_id": entity_id,
            "work_item_id": work_item_id,
            "entity": entity,
            "work_item": work_item,
            "blocks": [
                {
                    "type": "card",
                    "title": entity.get("name"),
                    "subtitle": f"work_item_id={work_item_id}",
                }
            ],
        }

    async def list_activity_tasks(
        self,
        namespace: str | None | NetworkleListActivityTasksArgs = None,
        work_item_state: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> JsonObject:
        if isinstance(namespace, NetworkleListActivityTasksArgs):
            args = namespace
        else:
            args = NetworkleListActivityTasksArgs(
                namespace=namespace,
                work_item_state=work_item_state,
                limit=limit,
                offset=offset,
            )
        query: dict[str, str] = {
            "limit": str(args.limit),
            "offset": str(args.offset),
        }
        if args.namespace is not None and args.namespace.strip():
            query["namespace"] = args.namespace.strip()
        if args.work_item_state is not None and args.work_item_state.strip():
            query["state"] = args.work_item_state.strip()
        path = f"{_API}/activity-tasks?{urlencode(query)}"
        raw = await self._http.get("networkle", path, headers=self._ns_headers())
        page = require_json_object(raw, "networkle.list_activity_tasks")
        items: list[JsonObject] = []
        for item in self._as_objects(page.get("items"), "networkle.list_activity_tasks.items"):
            state_value = item.get("state")
            kind_value = item.get("kind")
            items.append(
                {
                    "work_item_id": item.get("work_item_id"),
                    "title": item.get("title"),
                    "state": state_value,
                    "kind": kind_value,
                    "namespace": item.get("namespace"),
                }
            )
        return {
            "items": items,
            "total": page.get("total"),
            "limit": page.get("limit"),
            "offset": page.get("offset"),
            "count": len(items),
        }

    async def list_relationships(
        self,
        entity_id: str | None | NetworkleListRelationshipsArgs = None,
        namespace: str | None = None,
        limit: int = 200,
        cursor: str | None = None,
    ) -> JsonObject:
        if isinstance(entity_id, NetworkleListRelationshipsArgs):
            args = entity_id
        else:
            args = NetworkleListRelationshipsArgs(
                entity_id=entity_id,
                namespace=namespace,
                limit=limit,
                cursor=cursor,
            )
        ns = self._resolve_namespace(args.namespace)
        query: dict[str, str] = {"namespace": ns, "limit": str(args.limit)}
        if args.entity_id is not None and args.entity_id.strip():
            query["entity_id"] = args.entity_id.strip()
        if args.cursor is not None and args.cursor.strip():
            query["cursor"] = args.cursor.strip()
        path = f"{_API}/relationships?{urlencode(query)}"
        raw = await self._http.get("networkle", path, headers=self._ns_headers())
        page = require_json_object(raw, "networkle.list_relationships")
        items = self._as_objects(page.get("items"), "networkle.list_relationships.items")
        return {
            "items": items,
            "next_cursor": page.get("next_cursor"),
            "has_more": page.get("has_more"),
            "count": len(items),
        }

    async def delete_relationship(
        self,
        relationship_id: str | NetworkleDeleteRelationshipArgs,
    ) -> JsonObject:
        if isinstance(relationship_id, NetworkleDeleteRelationshipArgs):
            rid = relationship_id.relationship_id.strip()
        else:
            rid = relationship_id.strip()
        if not rid:
            raise ValueError("relationship_id is required")
        _ = await self._http.delete(
            "networkle",
            f"{_API}/relationships/{quote(rid, safe='')}",
            headers=self._ns_headers(),
        )
        return {"relationship_id": rid, "status": "deleted"}

    async def list_relationship_types(
        self,
        limit: int | NetworkleListRelationshipTypesArgs = 200,
        offset: int = 0,
    ) -> JsonObject:
        if isinstance(limit, NetworkleListRelationshipTypesArgs):
            args = limit
        else:
            args = NetworkleListRelationshipTypesArgs(limit=limit, offset=offset)
        path = f"{_API}/relationships/types/?limit={args.limit}&offset={args.offset}"
        raw = await self._http.get("networkle", path, headers=self._ns_headers())
        page = require_json_object(raw, "networkle.list_relationship_types")
        compact: list[JsonObject] = []
        for item in self._as_objects(page.get("items"), "networkle.list_relationship_types.items"):
            compact.append(
                {
                    "type_id": item.get("type_id"),
                    "name": item.get("name"),
                    "is_directed": item.get("is_directed"),
                    "inverse_type_id": item.get("inverse_type_id"),
                }
            )
        return {
            "items": compact,
            "total": page.get("total"),
            "limit": page.get("limit"),
            "offset": page.get("offset"),
            "count": len(compact),
        }

    async def entity_related(
        self,
        entity_id: str | NetworkleEntityRelatedArgs,
        direction: Literal["incoming", "outgoing", "both"] = "both",
        relationship_type: str | None = None,
        namespace: str | None = None,
    ) -> JsonObject:
        if isinstance(entity_id, NetworkleEntityRelatedArgs):
            args = entity_id
        else:
            args = NetworkleEntityRelatedArgs(
                entity_id=entity_id,
                direction=direction,
                relationship_type=relationship_type,
                namespace=namespace,
            )
        eid = args.entity_id.strip()
        if not eid:
            raise ValueError("entity_id is required")
        ns = self._resolve_namespace(args.namespace)
        query: dict[str, str] = {"direction": args.direction, "namespace": ns}
        if args.relationship_type is not None and args.relationship_type.strip():
            query["relationship_type"] = args.relationship_type.strip()
        path = f"{_API}/entities/{quote(eid, safe='')}/related?{urlencode(query)}"
        raw = await self._http.get("networkle", path, headers=self._ns_headers())
        related = require_json_object(raw, "networkle.entity_related")
        return {"related": related}

    async def shortest_path(
        self,
        from_entity_id: str | NetworkleShortestPathArgs,
        to_entity_id: str = "",
        max_depth: int = 10,
        namespace: str | None = None,
    ) -> JsonObject:
        if isinstance(from_entity_id, NetworkleShortestPathArgs):
            args = from_entity_id
        else:
            args = NetworkleShortestPathArgs(
                from_entity_id=from_entity_id,
                to_entity_id=to_entity_id,
                max_depth=max_depth,
                namespace=namespace,
            )
        src = args.from_entity_id.strip()
        dst = args.to_entity_id.strip()
        if not src or not dst:
            raise ValueError("from_entity_id and to_entity_id are required")
        ns = self._resolve_namespace(args.namespace)
        query = {
            "source_entity_id": src,
            "target_entity_id": dst,
            "max_depth": str(args.max_depth),
            "namespace": ns,
        }
        path = f"{_API}/relationships/path/?{urlencode(query)}"
        raw = await self._http.get("networkle", path, headers=self._ns_headers())
        result = require_json_object(raw, "networkle.shortest_path")
        return {"path": result}

    async def list_suggests(
        self,
        namespace: str | None | NetworkleListSuggestsArgs = None,
        status: str = "pending",
        limit: int = 50,
        offset: int = 0,
    ) -> JsonObject:
        if isinstance(namespace, NetworkleListSuggestsArgs):
            args = namespace
        else:
            args = NetworkleListSuggestsArgs(
                namespace=namespace,
                status=status,
                limit=limit,
                offset=offset,
            )
        ns = self._resolve_namespace(args.namespace)
        query = urlencode(
            {"status": args.status, "limit": str(args.limit), "offset": str(args.offset)}
        )
        path = f"{_API}/namespaces/{quote(ns, safe='')}/suggests?{query}"
        raw = await self._http.get("networkle", path, headers=self._ns_headers())
        page_obj = require_json_object(raw, "networkle.list_suggests")
        items_raw = page_obj.get("items")
        if not isinstance(items_raw, list):
            raise ValueError("networkle_list_suggests: items missing")
        items: list[JsonObject] = []
        for index, item in enumerate(items_raw):
            if isinstance(item, dict):
                items.append(
                    self._suggest_brief(
                        require_json_object(item, f"networkle.list_suggests.item[{index}]")
                    )
                )
        return {
            "namespace": ns,
            "items": items,
            "total": page_obj.get("total"),
            "limit": page_obj.get("limit"),
            "offset": page_obj.get("offset"),
            "count": len(items),
        }

    async def resolve_suggest(
        self,
        suggest_id: str | NetworkleSuggestIdArgs,
        namespace: str | None = None,
    ) -> JsonObject:
        if isinstance(suggest_id, NetworkleSuggestIdArgs):
            args = suggest_id
        else:
            args = NetworkleSuggestIdArgs(suggest_id=suggest_id, namespace=namespace)
        sid = args.suggest_id.strip()
        if not sid:
            raise ValueError("suggest_id is required")
        ns = self._resolve_namespace(args.namespace)
        path = (
            f"{_API}/namespaces/{quote(ns, safe='')}/suggests/"
            f"{quote(sid, safe='')}/resolve"
        )
        raw = await self._http.post("networkle", path, headers=self._ns_headers())
        brief = self._suggest_brief(require_json_object(raw, "networkle.resolve_suggest"))
        return {"suggest": brief}

    async def dismiss_suggest(
        self,
        suggest_id: str | NetworkleSuggestIdArgs,
        namespace: str | None = None,
    ) -> JsonObject:
        if isinstance(suggest_id, NetworkleSuggestIdArgs):
            args = suggest_id
        else:
            args = NetworkleSuggestIdArgs(suggest_id=suggest_id, namespace=namespace)
        sid = args.suggest_id.strip()
        if not sid:
            raise ValueError("suggest_id is required")
        ns = self._resolve_namespace(args.namespace)
        path = (
            f"{_API}/namespaces/{quote(ns, safe='')}/suggests/"
            f"{quote(sid, safe='')}/dismiss"
        )
        raw = await self._http.post("networkle", path, headers=self._ns_headers())
        brief = self._suggest_brief(require_json_object(raw, "networkle.dismiss_suggest"))
        return {"suggest": brief}

    async def knowledge_import_status(
        self,
        namespace: str | None | NetworkleKnowledgeImportStatusArgs = None,
        limit: int = 50,
        offset: int = 0,
    ) -> JsonObject:
        if isinstance(namespace, NetworkleKnowledgeImportStatusArgs):
            args = namespace
        else:
            args = NetworkleKnowledgeImportStatusArgs(
                namespace=namespace,
                limit=limit,
                offset=offset,
            )
        ns = self._resolve_namespace(args.namespace)
        query = urlencode(
            {
                "namespace": ns,
                "task_type": "knowledge_import",
                "limit": str(args.limit),
                "offset": str(args.offset),
            }
        )
        raw = await self._http.get(
            "networkle",
            f"{_API}/tasks?{query}",
            headers=self._ns_headers(),
        )
        page = require_json_object(raw, "networkle.knowledge_import_status")
        items: list[JsonObject] = []
        for task in self._as_objects(page.get("items"), "networkle.knowledge_import_status.items"):
            data: JsonValue = task.get("data")
            items.append(
                {
                    "task_id": task.get("task_id"),
                    "status": task.get("status"),
                    "stage": task.get("stage"),
                    "progress_pct": task.get("progress_pct"),
                    "error_message": task.get("error_message"),
                    "namespace": task.get("namespace"),
                    "data": data,
                }
            )
        return {
            "namespace": ns,
            "items": items,
            "total": page.get("total"),
            "limit": page.get("limit"),
            "offset": page.get("offset"),
            "count": len(items),
        }

    async def _poll_note_analyze_task(
        self,
        *,
        task_id: str,
        note_id: str,
        mode: Literal["analyze", "apply"],
    ) -> JsonObject:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + _NOTE_ANALYZE_POLL_SEC
        terminal = require_json_object(
            await self._http.get(
                "networkle",
                f"{_API}/tasks/{quote(task_id, safe='')}",
                headers=self._ns_headers(),
                timeout=30.0,
            ),
            "networkle.note_analyze.task",
        )
        while True:
            status = terminal.get("status")
            if status in ("completed", "failed", "cancelled"):
                break
            if loop.time() >= deadline:
                raise TimeoutError(
                    f"networkle note-analyze ({mode}) timed out task_id={task_id} last={terminal!r}"
                )
            await asyncio.sleep(_NOTE_ANALYZE_SLEEP_SEC)
            terminal = require_json_object(
                await self._http.get(
                    "networkle",
                    f"{_API}/tasks/{quote(task_id, safe='')}",
                    headers=self._ns_headers(),
                    timeout=30.0,
                ),
                "networkle.note_analyze.task",
            )

        status = terminal.get("status")
        if status != "completed":
            error_message = terminal.get("error_message")
            detail = (
                error_message
                if isinstance(error_message, str) and error_message.strip()
                else f"note-analyze {mode} {status}"
            )
            raise RuntimeError(detail)

        if mode == "apply":
            return {
                "note_id": note_id,
                "task_id": task_id,
                "mode": "apply",
                "task": terminal,
                "blocks": [
                    {
                        "type": "text",
                        "text": "Черновик анализа применён к графу.",
                    }
                ],
            }

        entity_raw = await self._http.get(
            "networkle",
            f"{_API}/entities/{quote(note_id, safe='')}",
            headers=self._ns_headers(),
            timeout=60.0,
        )
        entity = require_json_object(entity_raw, "networkle.note_analyze.entity")
        attributes = entity.get("attributes")
        draft_payload: JsonObject = {}
        if isinstance(attributes, dict):
            raw_draft = attributes.get("ai_analysis_draft")
            if isinstance(raw_draft, dict):
                draft_payload = require_json_object(raw_draft, "networkle.note_analyze.draft")

        summary = "Анализ выполнен."
        entities_list = draft_payload.get("entities")
        task_data = terminal.get("data")
        data_obj = task_data if isinstance(task_data, dict) else {}
        if isinstance(entities_list, list) and len(entities_list) > 0:
            summary = f"Найдено сущностей: {len(entities_list)}."
        else:
            cnt = data_obj.get("result_entities_count")
            if isinstance(cnt, int) and cnt > 0:
                summary = f"Найдено сущностей: {cnt}."

        analyze_payload: JsonObject = {"task_id": task_id, **draft_payload}
        if "result_entities_count" not in analyze_payload and "result_entities_count" in data_obj:
            analyze_payload["result_entities_count"] = data_obj["result_entities_count"]
        if (
            "result_relationships_count" not in analyze_payload
            and "result_relationships_count" in data_obj
        ):
            analyze_payload["result_relationships_count"] = data_obj["result_relationships_count"]

        blocks: list[JsonObject] = [
            {"type": "text", "text": summary},
            {
                "type": "actions",
                "buttons": [
                    {
                        "action_id": "networkle.entity.open",
                        "action_kind": "open_entity",
                        "label": "Открыть заметку",
                        "arguments": {"entity_id": note_id},
                        "context": {"entity_id": note_id, "entity_type": "note"},
                    }
                ],
            },
        ]
        return {"analyze": analyze_payload, "blocks": blocks}
