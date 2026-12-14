"""DI процесса flows."""

from collections.abc import AsyncIterator
from typing import Annotated

from apps.flows.src.a2a.task_projection_service import A2ATaskProjectionService
from apps.flows.src.channels.registry import create_default_channel_registry
from apps.flows.src.contracts import ChannelRegistryProtocol
from apps.flows.src.durable_execution.manager import DurableWorkflowRuntime
from apps.flows.src.evaluation.lab_service import EvaluationLabService
from apps.flows.src.models import TriggerType
from apps.flows.src.registry.nodes import NodeRegistry, create_default_node_registry
from apps.flows.src.runners.remote import RemoteSandboxRunner
from apps.flows.src.runtime.nodes import NodeConstructor
from apps.flows.src.services.agent_memory_provisioner import AgentMemoryNamespaceProvisioner
from apps.flows.src.services.browser_preview import (
    BrowserPreviewSessions,
    install_browser_preview_sessions,
    reset_browser_preview_sessions,
)
from apps.flows.src.services.chat_workspace import ChatWorkspaceService
from apps.flows.src.services.client_tool_dispatch import (
    ClientToolDispatchRedisClient,
    ClientToolDispatchService,
)
from apps.flows.src.services.code_agent_source_service import CodeAgentSourceService
from apps.flows.src.services.code_lsp_service import CodeLspService
from apps.flows.src.services.datasources.executors import build_datasource_executors
from apps.flows.src.services.flow_access_service import FlowAccessService
from apps.flows.src.services.flow_factory import FlowFactory
from apps.flows.src.services.flow_ingress_service import FlowIngressService
from apps.flows.src.services.flow_ui_assist_service import FlowUIAssistService
from apps.flows.src.services.flow_ui_share_service import FlowUIShareService
from apps.flows.src.services.flow_write_service import FlowWriteService
from apps.flows.src.services.hitl_conversation_service import HitlConversationService
from apps.flows.src.services.hitl_work_item_service import HitlWorkItemService
from apps.flows.src.services.lara_action_engine import LaraActionRedisClient
from apps.flows.src.services.lara_facade import LaraFacade
from apps.flows.src.services.mcp_branding_service import MCPServerBrandingService
from apps.flows.src.services.schedule_service import ScheduleService
from apps.flows.src.services.tool_approval import ToolApprovalRedisClient, ToolApprovalStore
from apps.flows.src.services.tool_tag_group_service import ToolTagGroupService
from apps.flows.src.tools.builtin_dependencies import builtin_tool_clients
from apps.flows.src.tools.registry import ToolRegistry
from apps.flows.src.triggers.executor import TriggerExecutor
from apps.flows.src.triggers.handlers.cron import CronTriggerHandler
from apps.flows.src.triggers.handlers.email import EmailTriggerHandler
from apps.flows.src.triggers.handlers.platform_event import PlatformEventTriggerHandler
from apps.flows.src.triggers.handlers.telegram import TelegramTriggerHandler
from apps.flows.src.triggers.handlers.webhook import WebhookTriggerHandler
from apps.flows.src.triggers.registry import TriggerRegistry
from core.ai.llm_models_service import LLMModelsService
from core.ai.runtime import LLMRuntime
from core.authz.service import AuthzService
from core.billing.service import BillingService
from core.clients.a2a_client import A2AClient
from core.clients.loki_client import LokiClient
from core.clients.rag_client import RagClient
from core.clients.redis_client import RedisClient
from core.clients.sandbox_client import SandboxClient
from core.clients.scheduler_client import SchedulerClient
from core.clients.service_client import ServiceClient
from core.clients.tempo_client import TempoClient
from core.config.models import (
    ImageGenConfig,
    LoggingConfig,
    ServerConfig,
    TracingConfig,
)
from core.data_tables.service import DataTableService
from core.datasources.service import DatasourceExecutors, DatasourceService
from core.di import http_di, recipe, task_di
from core.di.platform import PlatformDi
from core.integrations.company_credentials import CompanyIntegrationCredentialService
from core.integrations.oauth_service import OAuthService
from core.mail.service import MailService
from core.short_links.service import ShortLinkService
from core.variables.service import VariablesService
from core.worktracker.access_service import WorkQueueAccessService
from core.worktracker.queue_access import WorkQueueAccessPort
from core.worktracker.service import WorkItemService


@recipe
def node_registry() -> NodeRegistry:
    return create_default_node_registry()


@recipe
def work_queue_access(authz: AuthzService) -> WorkQueueAccessPort:
    return WorkQueueAccessService(authz)


@recipe
def lara_action_redis(redis_client: RedisClient) -> LaraActionRedisClient:
    return redis_client


@recipe
def tool_approval_redis(redis_client: RedisClient) -> ToolApprovalRedisClient:
    return redis_client


@recipe
def client_tool_presence_redis(redis_client: RedisClient) -> ClientToolDispatchRedisClient:
    return redis_client


@recipe
def channel_registry() -> ChannelRegistryProtocol:
    return create_default_channel_registry()


@recipe
def tool_registry(
    work_item_service: WorkItemService,
    schedule_service: ScheduleService,
    hitl_work_item_service: HitlWorkItemService,
    oauth_service: OAuthService,
    company_credentials: CompanyIntegrationCredentialService,
    lara_facade: LaraFacade,
    tool_approval_store: ToolApprovalStore,
    node_constructor: NodeConstructor,
    flow_factory: FlowFactory,
    billing_service: BillingService,
    mail_service: MailService,
    service_client: ServiceClient,
    rag_client: RagClient,
    sandbox_client: SandboxClient,
    sandbox_runner: RemoteSandboxRunner,
) -> ToolRegistry:
    registry = ToolRegistry(
        sandbox_runner=sandbox_runner,
        clients=builtin_tool_clients(
            work_item_service=work_item_service,
            schedule_service=schedule_service,
            hitl_work_item_service=hitl_work_item_service,
            oauth_service=oauth_service,
            company_credentials=company_credentials,
            lara_facade=lara_facade,
            tool_approval_store=tool_approval_store,
            billing_service=billing_service,
            mail_service=mail_service,
            service_client=service_client,
            rag_client=rag_client,
            sandbox_client=sandbox_client,
            sandbox_runner=sandbox_runner,
        ),
        node_constructor=node_constructor,
        flow_factory=flow_factory,
    )
    registry.register_builtin_tools()
    return registry


@recipe
def datasource_executors(
    workflow_runtime: DurableWorkflowRuntime,
    flow_factory: FlowFactory,
    tool_registry: ToolRegistry,
) -> DatasourceExecutors:
    return build_datasource_executors(
        workflow_runtime=workflow_runtime,
        flow_factory=flow_factory,
        tool_registry=tool_registry,
    )


@recipe
def tempo_client(tracing: TracingConfig) -> TempoClient:
    return TempoClient(base_url=tracing.tempo_http_url)


@recipe
def loki_client(logging: LoggingConfig) -> LokiClient:
    return LokiClient(base_url=logging.resolve_loki_query_http_base())


@recipe
def trigger_registry(
    server: ServerConfig,
    flow_factory: FlowFactory,
    redis_client: RedisClient,
    mail_service: MailService,
    trigger_executor: TriggerExecutor,
    scheduler_client: SchedulerClient,
) -> TriggerRegistry:
    base_url = server.get_flows_webhook_public_base_url()
    registry = TriggerRegistry(base_url=base_url)
    registry.register_handler(
        TriggerType.TELEGRAM, TelegramTriggerHandler(base_url, flow_factory=flow_factory, trigger_executor=trigger_executor)
    )
    registry.register_handler(
        TriggerType.EMAIL,
        EmailTriggerHandler(
            base_url,
            redis_client=redis_client,
            mail_service=mail_service,
            trigger_executor=trigger_executor,
        ),
    )
    registry.register_handler(
        TriggerType.PLATFORM_EVENT, PlatformEventTriggerHandler(
            base_url, redis_client=redis_client, trigger_executor=trigger_executor
        )
    )
    registry.register_handler(TriggerType.WEBHOOK, WebhookTriggerHandler(base_url, trigger_executor=trigger_executor))
    registry.register_handler(
        TriggerType.CRON,
        CronTriggerHandler(
            base_url,
            scheduler_client=scheduler_client,
            trigger_executor=trigger_executor,
        ),
    )
    return registry


@recipe
async def bind_browser_preview_sessions(
    browser_preview_sessions: BrowserPreviewSessions,
) -> AsyncIterator[None]:
    install_browser_preview_sessions(browser_preview_sessions)
    try:
        yield
    finally:
        reset_browser_preview_sessions()


class FlowsDi(
    PlatformDi,
    recipes=(
        work_queue_access,
        lara_action_redis,
        tool_approval_redis,
        client_tool_presence_redis,
        node_registry,
        channel_registry,
        tool_registry,
        datasource_executors,
        tempo_client,
        loki_client,
        trigger_registry,
    ),
):
    service_client: ServiceClient
    a2a_client: A2AClient
    tool_registry: ToolRegistry
    tool_tag_group_service: ToolTagGroupService
    llm_runtime: LLMRuntime
    image_gen: ImageGenConfig
    node_constructor: NodeConstructor
    sandbox_runner: RemoteSandboxRunner
    code_agent_source_service: CodeAgentSourceService
    sandbox_client: SandboxClient
    code_lsp_service: CodeLspService
    data_table_service: DataTableService
    datasource_executors: DatasourceExecutors
    datasource_service: DatasourceService
    client_tool_dispatch_service: ClientToolDispatchService
    workflow_runtime: DurableWorkflowRuntime
    flow_factory: FlowFactory
    flow_ingress_service: FlowIngressService
    chat_workspace_service: ChatWorkspaceService
    flow_access_service: FlowAccessService
    flow_write_service: FlowWriteService
    agent_memory_provisioner: AgentMemoryNamespaceProvisioner
    flow_ui_assist_service: FlowUIAssistService
    flow_ui_share_service: FlowUIShareService
    variables_service: VariablesService
    work_item_service: WorkItemService
    a2a_task_projection_service: A2ATaskProjectionService
    browser_preview_sessions: BrowserPreviewSessions
    hitl_conversation_service: HitlConversationService
    mcp_branding_service: MCPServerBrandingService
    evaluation_lab_service: EvaluationLabService
    lara_facade: LaraFacade
    llm_models_service: LLMModelsService
    loki_client: LokiClient
    short_link_service: ShortLinkService
    tempo_client: TempoClient
    trigger_registry: TriggerRegistry
    trigger_executor: TriggerExecutor


Di = Annotated[FlowsDi, http_di(FlowsDi), task_di(FlowsDi)]
