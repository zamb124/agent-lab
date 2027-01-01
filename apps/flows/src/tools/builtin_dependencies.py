"""Process-клиенты builtin tools. Сопоставление с параметром — по типу, не по имени."""

from __future__ import annotations

from typing import TypeAlias

from apps.flows.src.runners.remote import RemoteSandboxRunner
from apps.flows.src.services.browser_client import BrowserClient
from apps.flows.src.services.flows_client import FlowsClient
from apps.flows.src.services.google_workspace_client import GoogleWorkspaceClient
from apps.flows.src.services.hitl_client import HitlClient
from apps.flows.src.services.hitl_work_item_service import HitlWorkItemService
from apps.flows.src.services.lara_client import LaraClient
from apps.flows.src.services.lara_facade import LaraFacade
from apps.flows.src.services.schedule_service import ScheduleService
from core.billing.service import BillingService
from core.clients.datasource_client import DatasourceClient
from core.clients.documents_client import DocumentsClient
from core.clients.files_client import FilesClient
from core.clients.mail_client import MailClient
from core.clients.networkle_client import NetworkleClient
from core.clients.rag_client import RagClient
from core.clients.sandbox_client import SandboxClient
from core.clients.service_client import ServiceClient
from core.clients.stock_client import StockClient
from core.clients.sync_client import SyncClient
from core.clients.wiki_client import WikiClient
from core.integrations.company_credentials import CompanyIntegrationCredentialService
from core.integrations.oauth_service import OAuthService
from core.mail.service import MailService
from core.worktracker.service import WorkItemService

BuiltinToolClient: TypeAlias = (
    ScheduleService
    | WorkItemService
    | MailClient
    | HitlClient
    | GoogleWorkspaceClient
    | FlowsClient
    | LaraClient
    | BillingService
    | WikiClient
    | NetworkleClient
    | StockClient
    | SyncClient
    | RagClient
    | RemoteSandboxRunner
    | SandboxClient
    | DocumentsClient
    | DatasourceClient
    | FilesClient
    | BrowserClient
)


def builtin_tool_clients(
    *,
    schedule_service: ScheduleService,
    work_item_service: WorkItemService,
    mail_service: MailService,
    hitl_work_item_service: HitlWorkItemService,
    oauth_service: OAuthService,
    company_credentials: CompanyIntegrationCredentialService,
    lara_facade: LaraFacade,
    billing_service: BillingService,
    service_client: ServiceClient,
    rag_client: RagClient,
    sandbox_client: SandboxClient,
    sandbox_runner: RemoteSandboxRunner,
) -> tuple[BuiltinToolClient, ...]:
    """Собирает клиенты из уже выбранных process-сервисов."""
    return (
        schedule_service,
        work_item_service,
        MailClient(mail_service),
        HitlClient(hitl_work_item_service),
        GoogleWorkspaceClient(
            oauth_service=oauth_service,
            company_credentials=company_credentials,
        ),
        FlowsClient(
            lara_facade=lara_facade,
            service_client=service_client,
        ),
        LaraClient(lara_facade),
        billing_service,
        WikiClient(service_client),
        NetworkleClient(service_client),
        StockClient(service_client),
        SyncClient(service_client),
        rag_client,
        sandbox_client,
        sandbox_runner,
        DocumentsClient(service_client),
        DatasourceClient(service_client),
        FilesClient(service_client),
        BrowserClient(),
    )
