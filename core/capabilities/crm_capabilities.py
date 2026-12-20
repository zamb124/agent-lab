"""Действия crm для Sandbox и Flows."""

from __future__ import annotations

from core.capabilities.domain import CapabilityDomain
from core.clients.crm_client import CrmClient
from core.clients.crm_models import (
    CrmAnalyzeNoteTextArgs,
    CrmApplyAnalysisDraftArgs,
    CrmCapabilityCreateNoteArgs,
    CrmCreateActivityTaskArgs,
    CrmCreateEntityArgs,
    CrmCreateNoteAndAnalyzeArgs,
    CrmCreateRelationshipArgs,
    CrmDailySummaryArgs,
    CrmDeleteEntityArgs,
    CrmDeleteRelationshipArgs,
    CrmDiscardAnalysisDraftArgs,
    CrmEntityRelatedArgs,
    CrmGetEntityArgs,
    CrmKnowledgeImportStatusArgs,
    CrmListActivityTasksArgs,
    CrmListEntityTypesArgs,
    CrmListNotesArgs,
    CrmListRelationshipsArgs,
    CrmListRelationshipTypesArgs,
    CrmListSuggestsArgs,
    CrmMemoryImportArgs,
    CrmMemoryRecallArgs,
    CrmMemoryRetainArgs,
    CrmMergeEntitiesArgs,
    CrmPeriodSummaryArgs,
    CrmSearchEntitiesArgs,
    CrmShortestPathArgs,
    CrmSuggestIdArgs,
    CrmUpdateEntityArgs,
)
from core.types import JsonObject

_CRM_OUTPUT_SCHEMA: JsonObject = {
    "type": "object",
    "description": "Brief JSON from CrmClient (product-level fields, no HTTP envelope).",
}


CRM = CapabilityDomain[CrmClient]("crm", tags=["crm"], output=_CRM_OUTPUT_SCHEMA)

CRM.declare(
    "search_entities",
    "Search CRM entities",
    "Гибридный поиск по сущностям CRM (полнотекст + семантика, как строка «Поиск» в списке сущностей). Не добавляй фильтры по типу или пространству, если пользователь об этом не просил. Ответ — JSON: hits и blocks для чата.",
    CrmSearchEntitiesArgs,
    CrmClient.search_entities,
)
CRM.declare(
    "import_memory",
    "Link file excerpts to memory",
    "Link verified file passages to a writable private memory bank. Use the ref from read_file or documents_find with the file checksum and a single page. Select exact Markdown character offsets [start, end) and a short topic safe for bank members. Omit preview_digest for a read-only preview. Show the destination, subjects and excerpts to the user. Only after explicit approval repeat the same request with preview_digest. A correction replaces one evidence note, never all sources.",
    CrmMemoryImportArgs,
    CrmClient.import_memory,
    tool="crm_memory_import",
)
CRM.declare(
    "retain_memory",
    "Retain agent memory",
    "Writes text into the named NetWorkle memory space and queues its analysis (POST /crm/api/v1/memory/retain). namespace (Namespace.name of an agent_memory space) is required; repeats with the same idempotency_key never duplicate the note.",
    CrmMemoryRetainArgs,
    CrmClient.retain_memory,
    tool="crm_memory_retain",
)
CRM.declare(
    "recall_memory",
    "Recall agent memory",
    "Recalls agent memory from the named NetWorkle memory space and readable company spaces: full-text, semantic, graph expansion (1-2 hops) and occurred-time window arms, reranked and token-trimmed (POST /crm/api/v1/memory/recall). namespace is required.",
    CrmMemoryRecallArgs,
    CrmClient.recall_memory,
    tool="crm_memory_recall",
)
CRM.declare(
    "get_entity",
    "Get CRM entity",
    "Загружает сущность CRM по entity_id (GET /crm/api/v1/entities/{id}). Возвращает JSON и card-блок для чата.",
    CrmGetEntityArgs,
    CrmClient.get_entity,
)
CRM.declare(
    "create_entity",
    "Create CRM entity",
    "Создаёт сущность CRM (POST /crm/api/v1/entities): entity_type и name обязательны. namespace берётся из active_namespace если не указан. Для confirm-first заметок используй crm_create_note.",
    CrmCreateEntityArgs,
    CrmClient.create_entity,
)
CRM.declare(
    "update_entity",
    "Update CRM entity",
    "Updates a CRM entity (PUT /crm/api/v1/entities/{entity_id}). Pass only fields to change. Never invent entity_id.",
    CrmUpdateEntityArgs,
    CrmClient.update_entity,
)
CRM.declare(
    "delete_entity",
    "Delete CRM entity",
    "Cascade-deletes a CRM entity (DELETE /crm/api/v1/entities/{entity_id}). Confirm with the user first.",
    CrmDeleteEntityArgs,
    CrmClient.delete_entity,
)
CRM.declare(
    "merge_entities",
    "Merge CRM entities",
    "Merges source entity into survivor (POST /crm/api/v1/entities/merge). Survivor keeps entity_id; source is deleted.",
    CrmMergeEntitiesArgs,
    CrmClient.merge_entities,
)
CRM.declare(
    "create_note",
    "Create CRM note",
    "Creates a note entity in the active namespace (no Lara confirmation).",
    CrmCapabilityCreateNoteArgs,
    CrmClient.create_note,
    tool=False,
)
CRM.declare(
    "create_note_and_analyze",
    "Create CRM note and analyze",
    "Создаёт заметку в CRM и сразу запускает AI-анализ того же текста (извлечение сущностей). Передай name, description. Опционально note_date (YYYY-MM-DD), extract_entity_types, mentioned_entity_ids, namespace.",
    CrmCreateNoteAndAnalyzeArgs,
    CrmClient.create_note_and_analyze,
)
CRM.declare(
    "analyze_note_text",
    "Analyze CRM note",
    "Запускает AI-анализ заметки (mode=analyze): пишет ai_analysis_draft, не применяет изменения в граф. Обязательно: note_id. После согласия пользователя — crm_apply_analysis_draft или crm_discard_analysis_draft. Не вызывать без явного согласия на анализ.",
    CrmAnalyzeNoteTextArgs,
    CrmClient.analyze_note_text,
)
CRM.declare(
    "list_notes",
    "List CRM notes",
    "Lists CRM notes by note_date range (POST /crm/api/v1/entities/query, entity_type=note). date_from required; date_to optional (defaults to date_from).",
    CrmListNotesArgs,
    CrmClient.list_notes,
)
CRM.declare(
    "apply_analysis_draft",
    "Apply CRM note analysis draft",
    "Applies note AI analysis draft to the CRM graph (POST /crm/api/v1/tasks/note-analyze mode=apply). Use after crm_analyze_note_text when the user accepts the draft. Analyze ≠ apply.",
    CrmApplyAnalysisDraftArgs,
    CrmClient.apply_analysis_draft,
)
CRM.declare(
    "discard_analysis_draft",
    "Discard CRM note analysis draft",
    "Discards note AI analysis draft without applying (DELETE /crm/api/v1/entities/notes/{note_id}/analysis-draft).",
    CrmDiscardAnalysisDraftArgs,
    CrmClient.discard_analysis_draft,
)
CRM.declare(
    "list_entity_types",
    "List CRM entity types",
    "Каталог типов для namespace (GET /crm/api/v1/entity-types?namespace=).",
    CrmListEntityTypesArgs,
    CrmClient.list_entity_types,
)
CRM.declare(
    "daily_summary",
    "CRM daily summary",
    "Сводка заметок за один день (POST /crm/api/v1/entities/daily-summary, date YYYY-MM-DD). Для диапазона дат — crm_period_summary.",
    CrmDailySummaryArgs,
    CrmClient.daily_summary,
)
CRM.declare(
    "period_summary",
    "CRM period summary",
    "Period notes summary (POST /crm/api/v1/entities/period-summary, date_from/date_to YYYY-MM-DD).",
    CrmPeriodSummaryArgs,
    CrmClient.period_summary,
)
CRM.declare(
    "create_activity_task",
    "Create CRM activity task",
    "Creates CRM activity task pair: CRMEntity(task) + WorkItem(crm_activity) (POST /crm/api/v1/activity-tasks). Returns entity_id and work_item_id. Further work mutations — load work-items tools.",
    CrmCreateActivityTaskArgs,
    CrmClient.create_activity_task,
    tool_tags=("crm", "worktracker"),
)
CRM.declare(
    "list_activity_tasks",
    "List CRM activity tasks",
    "Lists CRM activity WorkItems (GET /crm/api/v1/activity-tasks). For state/board mutations use work_item_* tools.",
    CrmListActivityTasksArgs,
    CrmClient.list_activity_tasks,
    tool_tags=("crm", "worktracker"),
)
CRM.declare(
    "create_relationship",
    "Create CRM relationship",
    "Создаёт связь (POST /crm/api/v1/relationships между source и target).",
    CrmCreateRelationshipArgs,
    CrmClient.create_relationship,
)
CRM.declare(
    "list_relationships",
    "List CRM relationships",
    "Lists CRM relationships (GET /crm/api/v1/relationships). Prefer entity_id to list edges for one node. Returns items with relationship_id.",
    CrmListRelationshipsArgs,
    CrmClient.list_relationships,
)
CRM.declare(
    "delete_relationship",
    "Delete CRM relationship",
    "Deletes a CRM relationship by relationship_id (DELETE /crm/api/v1/relationships/{relationship_id}). Confirm with the user first.",
    CrmDeleteRelationshipArgs,
    CrmClient.delete_relationship,
)
CRM.declare(
    "list_relationship_types",
    "List CRM relationship types",
    "Lists relationship type catalog (GET /crm/api/v1/relationships/types/). Use type_id as relationship_type when creating edges.",
    CrmListRelationshipTypesArgs,
    CrmClient.list_relationship_types,
)
CRM.declare(
    "entity_related",
    "List related CRM entities",
    "One-hop related entities (GET /crm/api/v1/entities/{entity_id}/related). Returns incoming/outgoing/undirected.",
    CrmEntityRelatedArgs,
    CrmClient.entity_related,
)
CRM.declare(
    "shortest_path",
    "CRM shortest path",
    "Shortest weighted path between two entities (GET /crm/api/v1/relationships/path/?source_entity_id=&target_entity_id=). Returns directed and undirected paths.",
    CrmShortestPathArgs,
    CrmClient.shortest_path,
)
CRM.declare(
    "list_suggests",
    "List CRM suggests",
    "Lists CRM suggests for a namespace (GET /crm/api/v1/namespaces/{namespace}/suggests). Default status=pending.",
    CrmListSuggestsArgs,
    CrmClient.list_suggests,
)
CRM.declare(
    "resolve_suggest",
    "Resolve CRM suggest",
    "Resolves (accepts) a CRM suggest (POST /crm/api/v1/namespaces/{namespace}/suggests/{suggest_id}/resolve).",
    CrmSuggestIdArgs,
    CrmClient.resolve_suggest,
)
CRM.declare(
    "dismiss_suggest",
    "Dismiss CRM suggest",
    "Dismisses a CRM suggest (POST /crm/api/v1/namespaces/{namespace}/suggests/{suggest_id}/dismiss).",
    CrmSuggestIdArgs,
    CrmClient.dismiss_suggest,
)
CRM.declare(
    "knowledge_import_status",
    "CRM knowledge import status",
    "Lists knowledge_import CRM tasks for the namespace (GET /crm/api/v1/tasks?task_type=knowledge_import). Use when session counters show imports awaiting review or in progress.",
    CrmKnowledgeImportStatusArgs,
    CrmClient.knowledge_import_status,
)
