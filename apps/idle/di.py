"""DI idle_worker: очереди ``idle`` и ``a2a_push``."""

from collections.abc import AsyncIterator
from typing import Annotated

from core.ai.free_pool import PlatformFreeModelsCache
from core.ai.llm_models_service import LLMModelsService
from core.billing.span_billing_settlement import SpanBillingSettlement
from core.clients.redis_client import BrokerRedisClient
from core.clients.service_client import ServiceClient
from core.config.models import (
    DatabaseConfig,
    LLMConfig,
    PaymentProvidersConfig,
    ProxyConfig,
    TasksConfig,
)
from core.di import recipe
from core.di.boundary import http_di, task_di
from core.di.platform import PlatformDi
from core.files.backfill import FileRetentionBackfillService
from core.files.purge import FilePurgeService
from core.payments.service import PaymentService
from core.payments.sync_service import PaymentSyncService
from core.provider_balances import ProviderBalanceStore
from core.redis_inventory.service import RedisInventoryService
from core.scheduler.platform_schedules_gc import PlatformSchedulesGcService
from core.short_links import ShortLinkService
from core.worktracker.di import work_queue_access
from core.worktracker.service import WorkItemService


@recipe
async def broker_redis_client(tasks: TasksConfig) -> AsyncIterator[BrokerRedisClient]:
    if tasks.broker_url.strip() == "":
        raise ValueError("tasks.broker_url is required")
    client = BrokerRedisClient(tasks.broker_url)
    yield client
    await client.close()


class IdleDi(PlatformDi, recipes=(work_queue_access, broker_redis_client,)):
    database: DatabaseConfig
    provider_balance_store: ProviderBalanceStore
    llm: LLMConfig
    proxy: ProxyConfig
    file_purge_service: FilePurgeService
    file_retention_backfill_service: FileRetentionBackfillService
    payment_providers: PaymentProvidersConfig
    payment_service: PaymentService
    payment_sync_service: PaymentSyncService
    llm_models_service: LLMModelsService
    platform_free_models_cache: PlatformFreeModelsCache
    platform_schedules_gc_service: PlatformSchedulesGcService
    redis_inventory_service: RedisInventoryService
    work_items: WorkItemService
    service_client: ServiceClient
    span_billing_settlement: SpanBillingSettlement
    short_link_service: ShortLinkService


Di = Annotated[IdleDi, http_di(IdleDi), task_di(IdleDi)]
