"""Process-клиенты builtin tools. Сопоставление с параметром — по типу, не по имени."""

from __future__ import annotations

from typing import TypeAlias

from apps.flows.src.services.browser_client import BrowserClient
from apps.flows.src.services.flow_schedule_client import FlowScheduleClient
from apps.flows.src.services.flows_client import FlowsClient
from apps.flows.src.services.google_workspace_client import GoogleWorkspaceClient
from apps.flows.src.services.hitl_client import HitlClient
from apps.flows.src.services.hitl_work_item_service import HitlWorkItemService
from apps.flows.src.services.lara_client import LaraClient
from apps.flows.src.services.lara_facade import LaraFacade
from apps.flows.src.services.schedule_service import ScheduleService
from apps.flows.src.services.tool_approval import ToolApprovalStore
from core.billing.service import BillingService
from core.clients.capability_gateway_client import CapabilityGatewayClient
from core.clients.crm_client import CrmClient
from core.clients.data_table_client import DataTableClient
from core.clients.datasource_client import DatasourceClient
from core.clients.documents_client import DocumentsClient
from core.clients.files_client import FilesClient
from core.clients.mail_client import MailClient
from core.clients.rag_client import RagClient
from core.clients.search_client import SearchClient
from core.clients.service_client import ServiceClient
from core.clients.stock_client import StockClient
from core.clients.sync_client import SyncClient
from core.clients.wiki_client import WikiClient
from core.clients.worktracker_client import WorktrackerClient
from core.integrations.company_credentials import CompanyIntegrationCredentialService
from core.integrations.oauth_service import OAuthService
from core.mail.service import MailService
from core.worktracker.service import WorkItemService

BuiltinToolClient: TypeAlias = (
    WorktrackerClient
    | FlowScheduleClient
    | HitlClient
    | GoogleWorkspaceClient
    | FlowsClient
    | LaraClient
    | BillingService
    | MailClient
    | WikiClient
    | CrmClient
    | SyncClient
    | RagClient
    | CapabilityGatewayClient
    | DocumentsClient
    | DataTableClient
    | DatasourceClient
    | SearchClient
    | StockClient
    | FilesClient
    | BrowserClient
)


def builtin_tool_clients(
    *,
    work_item_service: WorkItemService,
    schedule_service: ScheduleService,
    hitl_work_item_service: HitlWorkItemService,
    oauth_service: OAuthService,
    company_credentials: CompanyIntegrationCredentialService,
    lara_facade: LaraFacade,
    tool_approval_store: ToolApprovalStore,
    billing_service: BillingService,
    mail_service: MailService,
    service_client: ServiceClient,
    rag_client: RagClient,
    capability_gateway_client: CapabilityGatewayClient,
) -> tuple[BuiltinToolClient, ...]:
    """Собирает клиенты из уже выбранных process-сервисов."""
    return (
        WorktrackerClient(work_item_service),
        FlowScheduleClient(schedule_service),
        HitlClient(hitl_work_item_service),
        GoogleWorkspaceClient(
            oauth_service=oauth_service,
            company_credentials=company_credentials,
        ),
        FlowsClient(
            lara_facade=lara_facade,
            tool_approval_store=tool_approval_store,
            service_client=service_client,
        ),
        LaraClient(lara_facade),
        billing_service,
        MailClient(mail_service),
        WikiClient(service_client),
        CrmClient(service_client),
        SyncClient(service_client),
        rag_client,
        capability_gateway_client,
        DocumentsClient(service_client),
        DataTableClient(service_client),
        DatasourceClient(service_client),
        SearchClient(service_client),
        StockClient(service_client),
        FilesClient(service_client),
        BrowserClient(capability_gateway_client),
    )
