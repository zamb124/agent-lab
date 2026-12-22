"""DI процесса networkle."""

from typing import Annotated

from apps.networkle.config import NetworkleSettings
from apps.networkle.integrations.amocrm.connector import AmoCRMConnector
from apps.networkle.integrations.registry import IntegrationRegistry
from apps.networkle.services.access_grant_service import AccessGrantService
from apps.networkle.services.access_request_service import AccessRequestService
from apps.networkle.services.attachment_service import AttachmentService
from apps.networkle.services.company_init_service import CompanyInitService
from apps.networkle.services.entity_service import EntityService
from apps.networkle.services.graph_service import GraphService
from apps.networkle.services.integration_auto_sync_service import IntegrationAutoSyncService
from apps.networkle.services.knowledge_import_text_store import KnowledgeImportTextStore
from apps.networkle.services.lara_namespace_service import LaraNamespaceService
from apps.networkle.services.memory_bank_service import MemoryBankService
from apps.networkle.services.namespace_template_service import NamespaceTemplateService
from apps.networkle.services.networkle_entity_access_service import NetworkleEntityAccessService
from apps.networkle.services.networkle_work_item_service import NetworkleWorkItemService
from apps.networkle.services.note_processing_service import NoteProcessingService
from apps.networkle.services.suggest_service import SuggestService
from apps.networkle.services.task_service import TaskService
from apps.networkle.services.user_person_service import UserPersonService
from core.authz.service import AuthzService
from core.billing.service import BillingService
from core.clients.a2a_client import A2AClient
from core.di import http_di, recipe, task_di
from core.di.platform import PlatformDi
from core.identity.integration_external_author import IntegrationExternalAuthorService
from core.integrations.oauth_service import OAuthService
from core.namespace import NamespaceService
from core.rag.base_provider import BaseRAGProvider
from core.rag.constants import RAG_IN_PROCESS_PROVIDER_ID
from core.rag.factory import get_rag_provider
from core.text_transforms import TextTransformService
from core.worktracker.access_service import WorkQueueAccessService
from core.worktracker.queue_access import WorkQueueAccessPort


@recipe
def networkle_rag_provider(billing_service: BillingService) -> BaseRAGProvider:
    return get_rag_provider(RAG_IN_PROCESS_PROVIDER_ID, billing_service=billing_service)


@recipe
def networkle_a2a_client(settings: NetworkleSettings) -> A2AClient:
    return A2AClient(timeout=settings.analysis_a2a_timeout_seconds)


@recipe
def work_queue_access(authz_service: AuthzService) -> WorkQueueAccessPort:
    return WorkQueueAccessService(authz_service)


@recipe
def integration_registry(
    oauth_service: OAuthService,
    networkle_rag_provider: BaseRAGProvider,
    entity_service: EntityService,
    namespace_service: NamespaceService,
    task_service: TaskService,
    integration_external_author_service: IntegrationExternalAuthorService,
    namespace_template_service: NamespaceTemplateService,
    networkle_entity_access_service: NetworkleEntityAccessService,
) -> IntegrationRegistry:
    return IntegrationRegistry(
        [
            AmoCRMConnector(
                oauth_service=oauth_service,
                rag=networkle_rag_provider,
                entity_service=entity_service,
                namespace_service=namespace_service,
                task_service=task_service,
                integration_external_author=integration_external_author_service,
                namespace_template_service=namespace_template_service,
                entity_access=networkle_entity_access_service,
            )
        ]
    )


NETWORKLE_RECIPES = (
    networkle_rag_provider,
    networkle_a2a_client,
    work_queue_access,
    integration_registry,
)

class NetworkleDi(PlatformDi, recipes=NETWORKLE_RECIPES):
    access_grant_service: AccessGrantService
    access_request_service: AccessRequestService
    attachment_service: AttachmentService
    company_init_service: CompanyInitService
    networkle_entity_access_service: NetworkleEntityAccessService
    networkle_rag_provider: BaseRAGProvider
    networkle_work_item_service: NetworkleWorkItemService
    entity_service: EntityService
    graph_service: GraphService
    knowledge_import_text_store: KnowledgeImportTextStore
    memory_bank_service: MemoryBankService
    integration_auto_sync_service: IntegrationAutoSyncService
    integration_registry: IntegrationRegistry
    lara_namespace_service: LaraNamespaceService
    namespace_template_service: NamespaceTemplateService
    note_processing_service: NoteProcessingService
    suggest_service: SuggestService
    task_service: TaskService
    text_transform_service: TextTransformService
    user_person_service: UserPersonService


Di = Annotated[NetworkleDi, http_di(NetworkleDi), task_di(NetworkleDi)]
