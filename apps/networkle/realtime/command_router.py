"""Регистрация WS command-handler'ов NetWorkle в `core.websocket`."""

from __future__ import annotations

from apps.networkle.di import NetworkleDi
from apps.networkle.models.access_request_models import AccessRequestCreate
from apps.networkle.models.api import (
    ActivityTaskCreateRequest,
    BulkCardsRequest,
    BulkCreateRequest,
    BulkDeleteRequest,
    BulkUpdateRequest,
    DailySummaryRequest,
    EntityCreate,
    EntitySearchQueryRequest,
    EntityTypeCreate,
    MemoryRecallRequest,
    MemoryRetainRequest,
    NamespaceCreateRequest,
    NamespaceTemplateCreateRequest,
    PeriodSummaryRequest,
    RelationshipCreate,
    RelationshipTypeCreate,
    SearchMentionsRequest,
    StartDailySummaryRequest,
    StartKnowledgeImportRequest,
    StartNoteAnalyzeRequest,
    StartPeriodSummaryRequest,
)
from apps.networkle.models.memory_contracts import MemoryPublishRequest
from apps.networkle.realtime.operations import (
    NetworkleAccessRequestIdPayload,
    NetworkleAccessRequestListPayload,
    NetworkleAccessRequestUpdatePayload,
    NetworkleActivityTasksListPayload,
    NetworkleAttachmentsAttachPayload,
    NetworkleAttachmentsRemovePayload,
    NetworkleCompanyInitPayload,
    NetworkleEntitiesAggregatePayload,
    NetworkleEntitiesInfluenceGraphPayload,
    NetworkleEntitiesRelatedPayload,
    NetworkleEntitiesTimelineBoundsPayload,
    NetworkleEntityIdPayload,
    NetworkleEntityTypeKeyPayload,
    NetworkleEntityTypePublicFieldsPayload,
    NetworkleEntityTypesListPayload,
    NetworkleEntityTypeUpdatePayload,
    NetworkleEntityUpdatePayload,
    NetworkleGrantCreatePayload,
    NetworkleGrantIdPayload,
    NetworkleGrantsListPayload,
    NetworkleIntegrationAuthorizePayload,
    NetworkleIntegrationAutoNoteAiPayload,
    NetworkleIntegrationAutoSyncPayload,
    NetworkleIntegrationNamespacePayload,
    NetworkleIntegrationProviderPayload,
    NetworkleLaraSummaryPayload,
    NetworkleNamespaceNamePayload,
    NetworkleNamespaceUpdatePayload,
    NetworkleNoteAnalysisDraftSavePayload,
    NetworkleNoteIdPayload,
    NetworkleOffsetPagePayload,
    NetworkleOverviewGraphPayload,
    NetworkleRelationshipIdPayload,
    NetworkleRelationshipsListPayload,
    NetworkleRelationshipsPathPayload,
    NetworkleSuggestKeyPayload,
    NetworkleSuggestsListPayload,
    NetworkleTaskIdPayload,
    NetworkleTasksListPayload,
    NetworkleTemplateIdPayload,
    NetworkleTemplateTypeRemovePayload,
    NetworkleTemplateTypeUpsertPayload,
    NetworkleTemplateUpdatePayload,
    op_access_requests_create,
    op_access_requests_item,
    op_access_requests_list,
    op_access_requests_update,
    op_activity_tasks_create,
    op_activity_tasks_list,
    op_attachments_attach,
    op_attachments_list,
    op_attachments_remove,
    op_entities_aggregate,
    op_entities_bulk_create,
    op_entities_bulk_delete,
    op_entities_bulk_update,
    op_entities_card,
    op_entities_cards_bulk,
    op_entities_create,
    op_entities_daily_summary,
    op_entities_exclusive_related,
    op_entities_export,
    op_entities_influence_graph,
    op_entities_item,
    op_entities_mentions_search,
    op_entities_merge,
    op_entities_overview_graph,
    op_entities_period_summary,
    op_entities_person_self,
    op_entities_query,
    op_entities_related,
    op_entities_relationships,
    op_entities_remove,
    op_entities_timeline_bounds,
    op_entities_update,
    op_entity_types_create,
    op_entity_types_item,
    op_entity_types_list,
    op_entity_types_public_fields,
    op_entity_types_update,
    op_grants_create,
    op_grants_item,
    op_grants_list,
    op_grants_remove,
    op_memory_catalog,
    op_memory_import,
    op_memory_policy,
    op_memory_policy_get,
    op_memory_publish,
    op_memory_read,
    op_memory_recall,
    op_memory_retain,
    op_memory_withdraw,
    op_namespace_integrations_authorize,
    op_namespace_integrations_auto_note_ai,
    op_namespace_integrations_auto_sync,
    op_namespace_integrations_custom_fields_sync,
    op_namespace_integrations_list,
    op_namespace_integrations_sync,
    op_namespaces_create,
    op_namespaces_editability,
    op_namespaces_ensure,
    op_namespaces_lara_summary,
    op_namespaces_list,
    op_namespaces_reflect,
    op_namespaces_update,
    op_networkle_company_init,
    op_notes_analysis_draft_discard,
    op_notes_analysis_draft_repair,
    op_notes_analysis_draft_save,
    op_notes_analysis_error_dismiss,
    op_notes_analyze,
    op_notes_markdown_format,
    op_relationship_types_create,
    op_relationship_types_list,
    op_relationships_create,
    op_relationships_item,
    op_relationships_list,
    op_relationships_path,
    op_relationships_remove,
    op_suggests_dismiss,
    op_suggests_list,
    op_suggests_resolve,
    op_tasks_cancel,
    op_tasks_created_entities,
    op_tasks_daily_summary_start,
    op_tasks_item,
    op_tasks_knowledge_import_start,
    op_tasks_list,
    op_tasks_period_summary_start,
    op_tasks_retry,
    op_tasks_review_complete,
    op_tasks_rollback,
    op_templates_create,
    op_templates_item,
    op_templates_list,
    op_templates_remove,
    op_templates_schema_options,
    op_templates_type_remove,
    op_templates_type_upsert,
    op_templates_update,
)
from apps.networkle.services.entity_export import NetworkleEntitiesExportPayload
from core.clients.networkle_memory import (
    MemoryBankPolicy,
    MemoryBankRef,
    MemoryPublicationRef,
    PublicationRecallRequest,
)
from core.clients.networkle_models import (
    NetworkleMemoryImportArgs,
    NetworkleMemoryReflectArgs,
    NetworkleMergeEntitiesArgs,
)
from core.websocket import EmptyPayload, Operation, RegisteredOperation

NETWORKLE_OPERATIONS: dict[str, RegisteredOperation[NetworkleDi]] = {
    "networkle/company/init_requested": Operation(
        payload_model=NetworkleCompanyInitPayload, fn=op_networkle_company_init
    ),
    "networkle/namespaces/list_requested": Operation(
        payload_model=NetworkleOffsetPagePayload, fn=op_namespaces_list
    ),
    "networkle/namespaces/create_requested": Operation(
        payload_model=NamespaceCreateRequest, fn=op_namespaces_create
    ),
    "networkle/namespaces/ensure_requested": Operation(
        payload_model=NamespaceCreateRequest, fn=op_namespaces_ensure
    ),
    "networkle/namespaces/update_requested": Operation(
        payload_model=NetworkleNamespaceUpdatePayload, fn=op_namespaces_update
    ),
    "networkle/namespaces/editability_requested": Operation(
        payload_model=NetworkleNamespaceNamePayload, fn=op_namespaces_editability
    ),
    "networkle/templates/list_requested": Operation(
        payload_model=NetworkleOffsetPagePayload, fn=op_templates_list
    ),
    "networkle/templates/item_requested": Operation(
        payload_model=NetworkleTemplateIdPayload, fn=op_templates_item
    ),
    "networkle/templates/create_requested": Operation(
        payload_model=NamespaceTemplateCreateRequest, fn=op_templates_create
    ),
    "networkle/templates/update_requested": Operation(
        payload_model=NetworkleTemplateUpdatePayload, fn=op_templates_update
    ),
    "networkle/templates/remove_requested": Operation(
        payload_model=NetworkleTemplateIdPayload, fn=op_templates_remove
    ),
    "networkle/templates/schema_options_requested": Operation(
        payload_model=EmptyPayload, fn=op_templates_schema_options
    ),
    "networkle/templates/type_upsert_requested": Operation(
        payload_model=NetworkleTemplateTypeUpsertPayload, fn=op_templates_type_upsert
    ),
    "networkle/templates/type_remove_requested": Operation(
        payload_model=NetworkleTemplateTypeRemovePayload, fn=op_templates_type_remove
    ),
    "networkle/entity_types/list_requested": Operation(
        payload_model=NetworkleEntityTypesListPayload, fn=op_entity_types_list
    ),
    "networkle/entity_types/item_requested": Operation(
        payload_model=NetworkleEntityTypeKeyPayload, fn=op_entity_types_item
    ),
    "networkle/entity_types/create_requested": Operation(
        payload_model=EntityTypeCreate, fn=op_entity_types_create
    ),
    "networkle/entity_types/update_requested": Operation(
        payload_model=NetworkleEntityTypeUpdatePayload, fn=op_entity_types_update
    ),
    "networkle/entity_types/public_fields_requested": Operation(
        payload_model=NetworkleEntityTypePublicFieldsPayload, fn=op_entity_types_public_fields
    ),
    "networkle/grants/list_requested": Operation(
        payload_model=NetworkleGrantsListPayload, fn=op_grants_list
    ),
    "networkle/grants/create_requested": Operation(
        payload_model=NetworkleGrantCreatePayload, fn=op_grants_create
    ),
    "networkle/grants/item_requested": Operation(
        payload_model=NetworkleGrantIdPayload, fn=op_grants_item
    ),
    "networkle/grants/remove_requested": Operation(
        payload_model=NetworkleGrantIdPayload, fn=op_grants_remove
    ),
    "networkle/entities/create_requested": Operation(
        payload_model=EntityCreate, fn=op_entities_create
    ),
    "networkle/entities/item_requested": Operation(
        payload_model=NetworkleEntityIdPayload, fn=op_entities_item
    ),
    "networkle/entities/update_requested": Operation(
        payload_model=NetworkleEntityUpdatePayload, fn=op_entities_update
    ),
    "networkle/entities/remove_requested": Operation(
        payload_model=NetworkleEntityIdPayload, fn=op_entities_remove
    ),
    "networkle/entities/query_requested": Operation(
        payload_model=EntitySearchQueryRequest, fn=op_entities_query
    ),
    "networkle/entities/mentions_search_requested": Operation(
        payload_model=SearchMentionsRequest, fn=op_entities_mentions_search
    ),
    "networkle/entities/merge_requested": Operation(
        payload_model=NetworkleMergeEntitiesArgs, fn=op_entities_merge
    ),
    "networkle/entities/bulk_create_requested": Operation(
        payload_model=BulkCreateRequest, fn=op_entities_bulk_create
    ),
    "networkle/entities/bulk_update_requested": Operation(
        payload_model=BulkUpdateRequest, fn=op_entities_bulk_update
    ),
    "networkle/entities/bulk_delete_requested": Operation(
        payload_model=BulkDeleteRequest, fn=op_entities_bulk_delete
    ),
    "networkle/entities/card_requested": Operation(
        payload_model=NetworkleEntityIdPayload, fn=op_entities_card
    ),
    "networkle/entities/aggregate_requested": Operation(
        payload_model=NetworkleEntitiesAggregatePayload, fn=op_entities_aggregate
    ),
    "networkle/entities/export_requested": Operation(
        payload_model=NetworkleEntitiesExportPayload, fn=op_entities_export
    ),
    "networkle/entities/cards_bulk_requested": Operation(
        payload_model=BulkCardsRequest, fn=op_entities_cards_bulk
    ),
    "networkle/notes/analysis_draft_save_requested": Operation(
        payload_model=NetworkleNoteAnalysisDraftSavePayload, fn=op_notes_analysis_draft_save
    ),
    "networkle/notes/analysis_draft_discard_requested": Operation(
        payload_model=NetworkleNoteIdPayload, fn=op_notes_analysis_draft_discard
    ),
    "networkle/notes/analysis_error_dismiss_requested": Operation(
        payload_model=NetworkleNoteIdPayload, fn=op_notes_analysis_error_dismiss
    ),
    "networkle/notes/analysis_draft_repair_requested": Operation(
        payload_model=NetworkleNoteIdPayload, fn=op_notes_analysis_draft_repair
    ),
    "networkle/notes/markdown_format_requested": Operation(
        payload_model=NetworkleNoteIdPayload, fn=op_notes_markdown_format
    ),
    "networkle/memory/catalog_requested": Operation(
        payload_model=EmptyPayload, fn=op_memory_catalog
    ),
    "networkle/memory/policy_get_requested": Operation(
        payload_model=MemoryBankRef, fn=op_memory_policy_get
    ),
    "networkle/memory/policy_requested": Operation(
        payload_model=MemoryBankPolicy, fn=op_memory_policy
    ),
    "networkle/memory/publish_requested": Operation(
        payload_model=MemoryPublishRequest, fn=op_memory_publish
    ),
    "networkle/memory/withdraw_requested": Operation(
        payload_model=MemoryPublicationRef, fn=op_memory_withdraw
    ),
    "networkle/memory/read_requested": Operation(
        payload_model=PublicationRecallRequest, fn=op_memory_read
    ),
    "networkle/memory/import_requested": Operation(
        payload_model=NetworkleMemoryImportArgs, fn=op_memory_import
    ),
    "networkle/memory/retain_requested": Operation(
        payload_model=MemoryRetainRequest, fn=op_memory_retain
    ),
    "networkle/memory/recall_requested": Operation(
        payload_model=MemoryRecallRequest, fn=op_memory_recall
    ),
    "networkle/namespaces/reflect_requested": Operation(
        payload_model=NetworkleMemoryReflectArgs, fn=op_namespaces_reflect
    ),
    "networkle/notes/analyze_requested": Operation(
        payload_model=StartNoteAnalyzeRequest, fn=op_notes_analyze
    ),
    "networkle/entities/person_self_requested": Operation(
        payload_model=EmptyPayload, fn=op_entities_person_self
    ),
    "networkle/entities/timeline_bounds_requested": Operation(
        payload_model=NetworkleEntitiesTimelineBoundsPayload, fn=op_entities_timeline_bounds
    ),
    "networkle/entities/overview_graph_requested": Operation(
        payload_model=NetworkleOverviewGraphPayload, fn=op_entities_overview_graph
    ),
    "networkle/entities/influence_graph_requested": Operation(
        payload_model=NetworkleEntitiesInfluenceGraphPayload, fn=op_entities_influence_graph
    ),
    "networkle/entities/related_requested": Operation(
        payload_model=NetworkleEntitiesRelatedPayload, fn=op_entities_related
    ),
    "networkle/entities/relationships_requested": Operation(
        payload_model=NetworkleEntityIdPayload, fn=op_entities_relationships
    ),
    "networkle/entities/exclusive_related_requested": Operation(
        payload_model=NetworkleEntityIdPayload, fn=op_entities_exclusive_related
    ),
    "networkle/relationships/path_requested": Operation(
        payload_model=NetworkleRelationshipsPathPayload, fn=op_relationships_path
    ),
    "networkle/relationships/list_requested": Operation(
        payload_model=NetworkleRelationshipsListPayload, fn=op_relationships_list
    ),
    "networkle/relationships/item_requested": Operation(
        payload_model=NetworkleRelationshipIdPayload, fn=op_relationships_item
    ),
    "networkle/relationships/create_requested": Operation(
        payload_model=RelationshipCreate, fn=op_relationships_create
    ),
    "networkle/relationships/remove_requested": Operation(
        payload_model=NetworkleRelationshipIdPayload, fn=op_relationships_remove
    ),
    "networkle/relationship_types/list_requested": Operation(
        payload_model=NetworkleOffsetPagePayload, fn=op_relationship_types_list
    ),
    "networkle/relationship_types/create_requested": Operation(
        payload_model=RelationshipTypeCreate, fn=op_relationship_types_create
    ),
    "networkle/suggests/list_requested": Operation(
        payload_model=NetworkleSuggestsListPayload, fn=op_suggests_list
    ),
    "networkle/suggests/resolve_requested": Operation(
        payload_model=NetworkleSuggestKeyPayload, fn=op_suggests_resolve
    ),
    "networkle/suggests/dismiss_requested": Operation(
        payload_model=NetworkleSuggestKeyPayload, fn=op_suggests_dismiss
    ),
    "networkle/access_requests/list_requested": Operation(
        payload_model=NetworkleAccessRequestListPayload, fn=op_access_requests_list
    ),
    "networkle/access_requests/create_requested": Operation(
        payload_model=AccessRequestCreate, fn=op_access_requests_create
    ),
    "networkle/access_requests/item_requested": Operation(
        payload_model=NetworkleAccessRequestIdPayload, fn=op_access_requests_item
    ),
    "networkle/access_requests/update_requested": Operation(
        payload_model=NetworkleAccessRequestUpdatePayload, fn=op_access_requests_update
    ),
    "networkle/entities/daily_summary_requested": Operation(
        payload_model=DailySummaryRequest, fn=op_entities_daily_summary
    ),
    "networkle/entities/period_summary_requested": Operation(
        payload_model=PeriodSummaryRequest, fn=op_entities_period_summary
    ),
    "networkle/namespaces/lara_summary_requested": Operation(
        payload_model=NetworkleLaraSummaryPayload, fn=op_namespaces_lara_summary
    ),
    "networkle/tasks/daily_summary_start_requested": Operation(
        payload_model=StartDailySummaryRequest, fn=op_tasks_daily_summary_start
    ),
    "networkle/tasks/period_summary_start_requested": Operation(
        payload_model=StartPeriodSummaryRequest, fn=op_tasks_period_summary_start
    ),
    "networkle/tasks/list_requested": Operation(
        payload_model=NetworkleTasksListPayload, fn=op_tasks_list
    ),
    "networkle/tasks/item_requested": Operation(
        payload_model=NetworkleTaskIdPayload, fn=op_tasks_item
    ),
    "networkle/tasks/created_entities_requested": Operation(
        payload_model=NetworkleTaskIdPayload, fn=op_tasks_created_entities
    ),
    "networkle/tasks/knowledge_import_start_requested": Operation(
        payload_model=StartKnowledgeImportRequest, fn=op_tasks_knowledge_import_start
    ),
    "networkle/tasks/review_complete_requested": Operation(
        payload_model=NetworkleTaskIdPayload, fn=op_tasks_review_complete
    ),
    "networkle/tasks/cancel_requested": Operation(
        payload_model=NetworkleTaskIdPayload, fn=op_tasks_cancel
    ),
    "networkle/tasks/rollback_requested": Operation(
        payload_model=NetworkleTaskIdPayload, fn=op_tasks_rollback
    ),
    "networkle/tasks/retry_requested": Operation(
        payload_model=NetworkleTaskIdPayload, fn=op_tasks_retry
    ),
    "networkle/activity_tasks/create_requested": Operation(
        payload_model=ActivityTaskCreateRequest, fn=op_activity_tasks_create
    ),
    "networkle/activity_tasks/list_requested": Operation(
        payload_model=NetworkleActivityTasksListPayload, fn=op_activity_tasks_list
    ),
    "networkle/attachments/list_requested": Operation(
        payload_model=NetworkleEntityIdPayload, fn=op_attachments_list
    ),
    "networkle/attachments/attach_requested": Operation(
        payload_model=NetworkleAttachmentsAttachPayload, fn=op_attachments_attach
    ),
    "networkle/attachments/remove_requested": Operation(
        payload_model=NetworkleAttachmentsRemovePayload, fn=op_attachments_remove
    ),
    "networkle/namespace_integrations/list_requested": Operation(
        payload_model=NetworkleIntegrationNamespacePayload, fn=op_namespace_integrations_list
    ),
    "networkle/namespace_integrations/authorize_requested": Operation(
        payload_model=NetworkleIntegrationAuthorizePayload,
        fn=op_namespace_integrations_authorize,
    ),
    "networkle/namespace_integrations/auto_sync_requested": Operation(
        payload_model=NetworkleIntegrationAutoSyncPayload,
        fn=op_namespace_integrations_auto_sync,
    ),
    "networkle/namespace_integrations/auto_note_ai_requested": Operation(
        payload_model=NetworkleIntegrationAutoNoteAiPayload,
        fn=op_namespace_integrations_auto_note_ai,
    ),
    "networkle/namespace_integrations/sync_requested": Operation(
        payload_model=NetworkleIntegrationProviderPayload, fn=op_namespace_integrations_sync
    ),
    "networkle/namespace_integrations/custom_fields_sync_requested": Operation(
        payload_model=NetworkleIntegrationProviderPayload,
        fn=op_namespace_integrations_custom_fields_sync,
    ),
}
