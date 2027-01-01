"""Каталог команд Frontend (консоль компании): `frontend/<entity>/<verb>_requested` → `op_*`."""

from __future__ import annotations

from apps.frontend.di import FrontendDi
from apps.frontend.models import (
    ApiKeyCreate,
    BillingHistoryRequest,
    ChangePlanRequest,
    CompanySettingsUpdate,
    CustomProviderCreate,
    PlatformBillingBalanceGrantRequest,
)
from apps.frontend.realtime.account_deletion_operations import (
    CloseDeletionRequest,
    DeletionRequestsListPayload,
    op_deletion_requests_close,
    op_deletion_requests_list,
)
from apps.frontend.realtime.agreement_operations import OfferRequest, PreviewInviteRequest
from apps.frontend.realtime.ai_providers_operations import (
    AIConnectionChange,
    AIProviderNetworkUpdate,
    AIProvidersCapabilityIdPayload,
    AIProvidersCapabilityPayload,
    AIProvidersSnapshotPayload,
    CustomProviderIdPayload,
    CustomProviderUpdatePayload,
    op_ai_providers_capability_remove,
    op_ai_providers_capability_update,
    op_ai_providers_connection_change,
    op_ai_providers_custom_create,
    op_ai_providers_custom_remove,
    op_ai_providers_custom_update,
    op_ai_providers_llm_context_remove,
    op_ai_providers_llm_context_update,
    op_ai_providers_network_update,
    op_ai_providers_resolved,
    op_ai_providers_snapshot,
)
from apps.frontend.realtime.authz_explorer_operations import (
    AuthzExplorerByObjectPayload,
    AuthzExplorerByUserPayload,
    AuthzExplorerObjectsPayload,
    AuthzExplorerWhyPayload,
    op_authz_explorer_by_object,
    op_authz_explorer_by_user,
    op_authz_explorer_objects,
    op_authz_explorer_revoke,
    op_authz_explorer_why,
)
from apps.frontend.realtime.billing_operations import (
    op_billing_payment_history,
    op_billing_plan_change,
    op_billing_quotes,
    op_billing_subscription,
    op_billing_usage,
)
from apps.frontend.realtime.companies_operations import (
    CompanyCreated,
    CompanyCreatePayload,
    CompanySlugCheckPayload,
    SystemAccessGrantPayload,
    SystemAccessRevokePayload,
    op_companies_slug_check,
    op_companies_system_access_grant,
    op_companies_system_access_revoke,
)
from apps.frontend.realtime.company_operations import (
    ApiKeyIdPayload,
    ApiKeyRenamePayload,
    InviteGeneratePayload,
    OffsetPayload,
    RouterActivityPayload,
    RouterKeyHistoryPayload,
    RouterKeyPausePayload,
    RouterKeyRotationPayload,
    TeamMemberIdPayload,
    TeamMemberRolesUpdatePayload,
    op_api_keys_create,
    op_api_keys_list,
    op_api_keys_rename,
    op_api_keys_revoke,
    op_company_settings_get,
    op_company_settings_update,
    op_invites_generate,
    op_provider_balances_list,
    op_router_key_archive,
    op_router_key_history,
    op_router_key_pause,
    op_router_key_rotate,
    op_router_project_activity,
    op_router_project_limits_list,
    op_router_project_limits_update,
    op_router_project_models_list,
    op_team_member_remove,
    op_team_member_roles_update,
)
from apps.frontend.realtime.company_storage_operations import (
    CompanyStorageCreatePayload,
    CompanyStorageIdPayload,
    CompanyStorageMigrationIdPayload,
    CompanyStorageMigrationStartPayload,
    CompanyStorageRotatePayload,
    CompanyStorageRoutePayload,
    StorageConnectionPayload,
    op_company_storage_migrations_get,
    op_company_storage_migrations_start,
    op_company_storage_routes_set,
    op_company_storages_create,
    op_company_storages_delete,
    op_company_storages_list,
    op_company_storages_probe,
    op_company_storages_rotate,
)
from apps.frontend.realtime.desktop_auth_operations import (
    DesktopAuthApprovePayload,
    DesktopAuthExchangePayload,
    op_desktop_auth_approve,
    op_desktop_auth_exchange,
)
from apps.frontend.realtime.embed_operations import (
    CreateEmbedConfigRequest,
    EmbedCodePayload,
    EmbedConfigsListPayload,
    EmbedConfigUpdatePayload,
    EmbedIdPayload,
    op_embed_configs_code,
    op_embed_configs_create,
    op_embed_configs_item,
    op_embed_configs_list,
    op_embed_configs_remove,
    op_embed_configs_update,
)
from apps.frontend.realtime.inference_operations import (
    LocalModelCancelPayload,
    LocalModelCreateRequest,
    LocalModelIdPayload,
    op_local_model_cancel,
    op_local_model_create,
    op_local_model_list,
    op_local_model_remove,
    op_local_model_retry,
)
from apps.frontend.realtime.leads_operations import LeadRequestsListPayload, op_lead_requests_list
from apps.frontend.realtime.llm_model_scores_operations import (
    LLMModelScoreDeletePayload,
    LLMModelScoreUpsertRequest,
    op_llm_model_scores_decide_spend,
    op_llm_model_scores_delete,
    op_llm_model_scores_list,
    op_llm_model_scores_probe_providers,
    op_llm_model_scores_refresh_cache,
    op_llm_model_scores_upsert,
)
from apps.frontend.realtime.namespace_operations import (
    ConsoleNamespaceCreatePayload,
    ConsoleNamespacesListPayload,
    op_namespaces_console_create,
    op_namespaces_console_list,
    op_namespaces_personal,
)
from apps.frontend.realtime.operations import op_dashboard_stats
from apps.frontend.realtime.platform_billing_operations import (
    LedgerEntry,
    LedgerPage,
    PlatformBillingCompanyIdPayload,
    PlatformBillingCompanyPricesPutPayload,
    PlatformBillingCompanyQueryPayload,
    PlatformBillingFacetPayload,
    PlatformBillingOverviewPayload,
    PlatformBillingPricesPutPayload,
    PlatformBillingSettlementRulesPutPayload,
    PlatformBillingUsageReportPayload,
    PostingResult,
    op_platform_billing_balance_grant,
    op_platform_billing_companies_overview,
    op_platform_billing_company_prices,
    op_platform_billing_company_prices_update,
    op_platform_billing_company_resolve,
    op_platform_billing_default_settlement_rules,
    op_platform_billing_facet_companies,
    op_platform_billing_facet_resource_names,
    op_platform_billing_facet_usage_types,
    op_platform_billing_prices,
    op_platform_billing_prices_update,
    op_platform_billing_settlement_rules,
    op_platform_billing_settlement_rules_update,
    op_platform_billing_usage_report,
)
from apps.frontend.realtime.platform_tracing_operations import (
    TracingFacetPayload,
    TracingSpansPayload,
    TracingTraceIdPayload,
    op_platform_tracing_facet_companies,
    op_platform_tracing_facet_event_types,
    op_platform_tracing_facet_namespaces,
    op_platform_tracing_facet_operations,
    op_platform_tracing_facet_services,
    op_platform_tracing_facet_users,
    op_platform_tracing_spans,
    op_platform_tracing_trace_tree,
)
from core.ai.free_spend import FreeSpendDecision
from core.authz.explorer import AuthzExplorerRevokeRequest
from core.billing.router import RouterProjectLimits
from core.identity.agreements import Offer
from core.identity.badge_operations import (
    BADGES_BIND_OPERATION,
    BADGES_LIST_OPERATION,
    BADGES_UNBIND_OPERATION,
)
from core.identity.team_operations import TEAM_MEMBERS_LIST_OPERATION
from core.llm_context.models import CompanyContextPatch
from core.models.payment_models import (
    CreatePaymentRequest,
    CreatePaymentResponse,
    PaymentConfirmation,
    PaymentQuote,
)
from core.payments.invoices import BankReceipt
from core.websocket import EmptyPayload, Operation, RegisteredOperation

# Realtime inbound mints an internal JWT. Only HTTP carries the original interactive session.
HTTP_WIRE_MODELS = (
    CompanyCreatePayload, CompanyCreated, OfferRequest, PreviewInviteRequest, Offer,
    CreatePaymentRequest, PaymentConfirmation, PaymentQuote, CreatePaymentResponse,
    LedgerEntry, LedgerPage, BankReceipt, PostingResult,
)


FRONTEND_OPERATIONS: dict[str, RegisteredOperation[FrontendDi]] = {
    "frontend/local_models/list_requested": Operation(payload_model=EmptyPayload, fn=op_local_model_list),
    "frontend/local_models/create_requested": Operation(
        payload_model=LocalModelCreateRequest, fn=op_local_model_create,
    ),
    "frontend/local_models/remove_requested": Operation(payload_model=LocalModelIdPayload, fn=op_local_model_remove),
    "frontend/local_models/cancel_requested": Operation(payload_model=LocalModelCancelPayload, fn=op_local_model_cancel),
    "frontend/local_models/retry_requested": Operation(payload_model=LocalModelIdPayload, fn=op_local_model_retry),
    "frontend/dashboard/stats_requested": Operation(payload_model=EmptyPayload, fn=op_dashboard_stats),
    "frontend/provider_balances/list_requested": Operation(
        payload_model=EmptyPayload, fn=op_provider_balances_list
    ),
    "frontend/company_settings/get_requested": Operation(
        payload_model=EmptyPayload, fn=op_company_settings_get
    ),
    "frontend/company_settings/update_requested": Operation(
        payload_model=CompanySettingsUpdate, fn=op_company_settings_update
    ),
    "frontend/company_storages/list_requested": Operation(
        payload_model=EmptyPayload, fn=op_company_storages_list
    ),
    "frontend/company_storages/create_requested": Operation(
        payload_model=CompanyStorageCreatePayload, fn=op_company_storages_create
    ),
    "frontend/company_storages/probe_requested": Operation(
        payload_model=StorageConnectionPayload, fn=op_company_storages_probe
    ),
    "frontend/company_storages/rotate_credentials_requested": Operation(
        payload_model=CompanyStorageRotatePayload, fn=op_company_storages_rotate
    ),
    "frontend/company_storages/delete_requested": Operation(
        payload_model=CompanyStorageIdPayload, fn=op_company_storages_delete
    ),
    "frontend/company_storage_routes/set_requested": Operation(
        payload_model=CompanyStorageRoutePayload, fn=op_company_storage_routes_set
    ),
    "frontend/company_storage_migrations/start_requested": Operation(
        payload_model=CompanyStorageMigrationStartPayload, fn=op_company_storage_migrations_start
    ),
    "frontend/company_storage_migrations/get_requested": Operation(
        payload_model=CompanyStorageMigrationIdPayload, fn=op_company_storage_migrations_get
    ),
    "frontend/team/list_requested": TEAM_MEMBERS_LIST_OPERATION,
    "frontend/team/update_requested": Operation(
        payload_model=TeamMemberRolesUpdatePayload, fn=op_team_member_roles_update
    ),
    "frontend/team/remove_requested": Operation(payload_model=TeamMemberIdPayload, fn=op_team_member_remove),
    "frontend/badges/list_requested": BADGES_LIST_OPERATION,
    "frontend/badges/bind_requested": BADGES_BIND_OPERATION,
    "frontend/badges/unbind_requested": BADGES_UNBIND_OPERATION,
    "frontend/invites/generate_requested": Operation(payload_model=InviteGeneratePayload, fn=op_invites_generate),
    "frontend/router_project_activity/load_requested": Operation(
        payload_model=RouterActivityPayload, fn=op_router_project_activity,
    ),
    "frontend/router_project_models/list_requested": Operation(
        payload_model=OffsetPayload, fn=op_router_project_models_list,
    ),
    "frontend/router_project_limits/list_requested": Operation(
        payload_model=OffsetPayload, fn=op_router_project_limits_list,
    ),
    "frontend/router_project_limits/update_requested": Operation(
        payload_model=RouterProjectLimits, fn=op_router_project_limits_update,
    ),
    "frontend/api_keys/list_requested": Operation(payload_model=OffsetPayload, fn=op_api_keys_list),
    "frontend/desktop_auth/approve_requested": Operation(
        payload_model=DesktopAuthApprovePayload, fn=op_desktop_auth_approve
    ),
    "frontend/desktop_auth/exchange_requested": Operation(
        payload_model=DesktopAuthExchangePayload, fn=op_desktop_auth_exchange
    ),
    "frontend/api_keys/create_requested": Operation(payload_model=ApiKeyCreate, fn=op_api_keys_create),
    "frontend/api_keys/rotate_requested": Operation(payload_model=RouterKeyRotationPayload, fn=op_router_key_rotate),
    "frontend/api_keys/archive_requested": Operation(payload_model=OffsetPayload, fn=op_router_key_archive),
    "frontend/api_keys/history_requested": Operation(payload_model=RouterKeyHistoryPayload, fn=op_router_key_history),
    "frontend/api_keys/pause_requested": Operation(payload_model=RouterKeyPausePayload, fn=op_router_key_pause),
    "frontend/api_keys/update_requested": Operation(payload_model=ApiKeyRenamePayload, fn=op_api_keys_rename),
    "frontend/api_keys/remove_requested": Operation(payload_model=ApiKeyIdPayload, fn=op_api_keys_revoke),
    "frontend/namespaces/list_requested": Operation(
        payload_model=ConsoleNamespacesListPayload, fn=op_namespaces_console_list
    ),
    "frontend/namespaces/create_requested": Operation(
        payload_model=ConsoleNamespaceCreatePayload, fn=op_namespaces_console_create
    ),
    "frontend/namespaces/personal_requested": Operation(payload_model=EmptyPayload, fn=op_namespaces_personal),
    "frontend/companies/slug_check_requested": Operation(
        payload_model=CompanySlugCheckPayload, fn=op_companies_slug_check
    ),
    "frontend/companies/system_access_grant_requested": Operation(
        payload_model=SystemAccessGrantPayload, fn=op_companies_system_access_grant
    ),
    "frontend/companies/system_access_revoke_requested": Operation(
        payload_model=SystemAccessRevokePayload, fn=op_companies_system_access_revoke
    ),
    "frontend/authz_explorer/by_user_requested": Operation(
        payload_model=AuthzExplorerByUserPayload, fn=op_authz_explorer_by_user
    ),
    "frontend/authz_explorer/by_object_requested": Operation(
        payload_model=AuthzExplorerByObjectPayload, fn=op_authz_explorer_by_object
    ),
    "frontend/authz_explorer/why_requested": Operation(payload_model=AuthzExplorerWhyPayload, fn=op_authz_explorer_why),
    "frontend/authz_explorer/objects_requested": Operation(
        payload_model=AuthzExplorerObjectsPayload, fn=op_authz_explorer_objects
    ),
    "frontend/authz_explorer/revoke_requested": Operation(
        payload_model=AuthzExplorerRevokeRequest, fn=op_authz_explorer_revoke
    ),
    "frontend/billing/quotes_requested": Operation(payload_model=EmptyPayload, fn=op_billing_quotes),
    "frontend/billing/subscription_requested": Operation(
        payload_model=EmptyPayload, fn=op_billing_subscription
    ),
    "frontend/billing/usage_requested": Operation(payload_model=EmptyPayload, fn=op_billing_usage),
    "frontend/billing/plan_change_requested": Operation(payload_model=ChangePlanRequest, fn=op_billing_plan_change),
    "frontend/billing/payment_history_requested": Operation(
        payload_model=BillingHistoryRequest, fn=op_billing_payment_history
    ),
    "frontend/platform_billing/companies_overview_requested": Operation(
        payload_model=PlatformBillingOverviewPayload, fn=op_platform_billing_companies_overview
    ),
    "frontend/platform_billing/balance_grant_requested": Operation(
        payload_model=PlatformBillingBalanceGrantRequest, fn=op_platform_billing_balance_grant
    ),
    "frontend/platform_billing/company_resolve_requested": Operation(
        payload_model=PlatformBillingCompanyQueryPayload, fn=op_platform_billing_company_resolve
    ),
    "frontend/platform_billing/facet_companies_requested": Operation(
        payload_model=PlatformBillingFacetPayload, fn=op_platform_billing_facet_companies
    ),
    "frontend/platform_billing/prices_requested": Operation(
        payload_model=EmptyPayload, fn=op_platform_billing_prices
    ),
    "frontend/platform_billing/prices_update_requested": Operation(
        payload_model=PlatformBillingPricesPutPayload, fn=op_platform_billing_prices_update
    ),
    "frontend/platform_billing/default_settlement_rules_requested": Operation(
        payload_model=EmptyPayload, fn=op_platform_billing_default_settlement_rules
    ),
    "frontend/platform_billing/settlement_rules_requested": Operation(
        payload_model=PlatformBillingCompanyIdPayload, fn=op_platform_billing_settlement_rules
    ),
    "frontend/platform_billing/settlement_rules_update_requested": Operation(
        payload_model=PlatformBillingSettlementRulesPutPayload, fn=op_platform_billing_settlement_rules_update
    ),
    "frontend/platform_billing/company_prices_requested": Operation(
        payload_model=PlatformBillingCompanyIdPayload, fn=op_platform_billing_company_prices
    ),
    "frontend/platform_billing/company_prices_update_requested": Operation(
        payload_model=PlatformBillingCompanyPricesPutPayload, fn=op_platform_billing_company_prices_update
    ),
    "frontend/platform_billing/facet_usage_types_requested": Operation(
        payload_model=PlatformBillingFacetPayload, fn=op_platform_billing_facet_usage_types
    ),
    "frontend/platform_billing/facet_resource_names_requested": Operation(
        payload_model=PlatformBillingFacetPayload, fn=op_platform_billing_facet_resource_names
    ),
    "frontend/platform_billing/usage_report_requested": Operation(
        payload_model=PlatformBillingUsageReportPayload, fn=op_platform_billing_usage_report
    ),
    "frontend/platform_tracing/facet_companies_requested": Operation(
        payload_model=TracingFacetPayload, fn=op_platform_tracing_facet_companies
    ),
    "frontend/platform_tracing/facet_users_requested": Operation(
        payload_model=TracingFacetPayload, fn=op_platform_tracing_facet_users
    ),
    "frontend/platform_tracing/facet_services_requested": Operation(
        payload_model=TracingFacetPayload, fn=op_platform_tracing_facet_services
    ),
    "frontend/platform_tracing/facet_event_types_requested": Operation(
        payload_model=TracingFacetPayload, fn=op_platform_tracing_facet_event_types
    ),
    "frontend/platform_tracing/facet_namespaces_requested": Operation(
        payload_model=TracingFacetPayload, fn=op_platform_tracing_facet_namespaces
    ),
    "frontend/platform_tracing/facet_operations_requested": Operation(
        payload_model=TracingFacetPayload, fn=op_platform_tracing_facet_operations
    ),
    "frontend/platform_tracing/spans_requested": Operation(payload_model=TracingSpansPayload, fn=op_platform_tracing_spans),
    "frontend/platform_tracing/trace_tree_requested": Operation(
        payload_model=TracingTraceIdPayload, fn=op_platform_tracing_trace_tree
    ),
    "frontend/llm_model_scores/list_requested": Operation(
        payload_model=EmptyPayload, fn=op_llm_model_scores_list
    ),
    "frontend/llm_model_scores/upsert_requested": Operation(
        payload_model=LLMModelScoreUpsertRequest, fn=op_llm_model_scores_upsert
    ),
    "frontend/llm_model_scores/delete_requested": Operation(
        payload_model=LLMModelScoreDeletePayload, fn=op_llm_model_scores_delete
    ),
    "frontend/llm_model_scores/decide_spend_requested": Operation(
        payload_model=FreeSpendDecision, fn=op_llm_model_scores_decide_spend
    ),
    "frontend/llm_model_scores/refresh_cache_requested": Operation(
        payload_model=EmptyPayload, fn=op_llm_model_scores_refresh_cache
    ),
    "frontend/llm_model_scores/probe_providers_requested": Operation(
        payload_model=EmptyPayload, fn=op_llm_model_scores_probe_providers
    ),
    "frontend/ai_providers/snapshot_requested": Operation(
        payload_model=AIProvidersSnapshotPayload, fn=op_ai_providers_snapshot
    ),
    "frontend/ai_providers/llm_context_update_requested": Operation(
        payload_model=CompanyContextPatch, fn=op_ai_providers_llm_context_update
    ),
    "frontend/ai_providers/llm_context_remove_requested": Operation(
        payload_model=EmptyPayload, fn=op_ai_providers_llm_context_remove
    ),
    "frontend/ai_providers/connection_change_requested": Operation(
        payload_model=AIConnectionChange, fn=op_ai_providers_connection_change
    ),
    "frontend/ai_providers/network_update_requested": Operation(
        payload_model=AIProviderNetworkUpdate, fn=op_ai_providers_network_update
    ),
    "frontend/ai_providers/capability_update_requested": Operation(
        payload_model=AIProvidersCapabilityPayload, fn=op_ai_providers_capability_update
    ),
    "frontend/ai_providers/capability_remove_requested": Operation(
        payload_model=AIProvidersCapabilityIdPayload, fn=op_ai_providers_capability_remove
    ),
    "frontend/ai_providers/custom_create_requested": Operation(
        payload_model=CustomProviderCreate, fn=op_ai_providers_custom_create
    ),
    "frontend/ai_providers/custom_update_requested": Operation(
        payload_model=CustomProviderUpdatePayload, fn=op_ai_providers_custom_update
    ),
    "frontend/ai_providers/custom_remove_requested": Operation(
        payload_model=CustomProviderIdPayload, fn=op_ai_providers_custom_remove
    ),
    "frontend/ai_providers/resolved_requested": Operation(
        payload_model=EmptyPayload, fn=op_ai_providers_resolved
    ),
    "frontend/embed_configs/create_requested": Operation(
        payload_model=CreateEmbedConfigRequest, fn=op_embed_configs_create
    ),
    "frontend/embed_configs/list_requested": Operation(
        payload_model=EmbedConfigsListPayload, fn=op_embed_configs_list
    ),
    "frontend/embed_configs/item_requested": Operation(payload_model=EmbedIdPayload, fn=op_embed_configs_item),
    "frontend/embed_configs/update_requested": Operation(
        payload_model=EmbedConfigUpdatePayload, fn=op_embed_configs_update
    ),
    "frontend/embed_configs/remove_requested": Operation(payload_model=EmbedIdPayload, fn=op_embed_configs_remove),
    "frontend/embed_configs/code_requested": Operation(payload_model=EmbedCodePayload, fn=op_embed_configs_code),
    "frontend/deletion_requests/list_requested": Operation(
        payload_model=DeletionRequestsListPayload, fn=op_deletion_requests_list
    ),
    "frontend/deletion_requests/close_requested": Operation(
        payload_model=CloseDeletionRequest, fn=op_deletion_requests_close
    ),
    "frontend/lead_requests/list_requested": Operation(payload_model=LeadRequestsListPayload, fn=op_lead_requests_list),
}
