"""FastAPI entrypoint для scheduler control-plane."""


from apps.flows.src.tasks.task_names import (
    TASK_CLIENT_TOOLS_DEADLINE_TICK,
    TASK_MCP_CATALOG_CRAWL,
    TASK_MCP_CATALOG_RESYNC_TOOLS,
    TASK_TOOL_TAG_GROUPS_DESCRIBE_TICK,
)
from apps.geo.tasks.task_names import (
    GEO_DATAMOS_SYNC,
    GEO_ENRICH_TICK,
    GEO_GAR_SYNC,
    GEO_NSPD_CRAWL,
    GEO_OSM_DIFF_TICK,
    GEO_OSM_SYNC_TICK,
    GEO_OVERTURE_SYNC,
    GEO_TILES_SYNC,
)
from apps.idle.tasks.task_names import (
    TASK_A2A_PENDING_SWEEP_TICK,
    TASK_CALENDAR_SYNC_MEETING_REMINDER_TICK,
    TASK_CALENDAR_SYNC_TICK,
    TASK_CBR_RATE_REFRESH,
    TASK_CONTRACT_ARCHIVE,
    TASK_FILE_RETENTION_BACKFILL_TICK,
    TASK_FILE_RETENTION_PURGE_TICK,
    TASK_LEDGER_AUDIT,
    TASK_PAYMENT_INBOX,
    TASK_PAYMENT_SYNC_TICK,
    TASK_PLATFORM_SCHEDULES_GC_TICK,
    TASK_REALTIME_PRESENCE_TICK,
    TASK_REDIS_INVENTORY_TICK,
    TASK_ROUTER_REVIEW_TICK,
    TASK_SPAN_BILLING_SETTLEMENT_TICK,
)
from apps.networkle.tasks.task_names import (
    NETWORKLE_RECONCILE_DAILY_SUMMARY,
    NETWORKLE_REFRESH_MEMORY_BANKS,
)
from apps.rag.tasks.task_names import (
    RAG_CLEANUP_EXPIRED_DOCUMENTS_TICK,
    RAG_CLEANUP_ORPHAN_COMPANY_CHUNKS_TICK,
    RAG_REEMBED_STALE_DOCUMENTS_TICK,
)
from apps.scheduler.api.v1 import api_v1_router
from apps.scheduler.bootstrap import ensure_cron_schedule, ensure_interval_schedule
from apps.scheduler.config import SchedulerSettings, get_scheduler_settings
from apps.scheduler.crawl_schedule_bootstrap import ensure_search_crawl_schedules
from apps.scheduler.di import SchedulerDi
from apps.scheduler.realtime.command_router import SCHEDULER_OPERATIONS
from apps.search.tasks.task_names import TASK_REFRESH_SEARCH_BALANCES
from apps.stock.tasks.task_names import (
    STOCK_CLAIMS_GC_TICK,
    STOCK_CYCLE_COUNT_TICK,
    STOCK_LANE_GC_TICK,
    STOCK_LANE_RELAY_TICK,
    STOCK_RECONCILE_TICK,
    STOCK_REORDER_TICK,
)
from core.ai.task_names import (
    TASK_REFRESH_AI_BALANCES,
    TASK_REFRESH_PLATFORM_FREE_MODELS,
    TASK_SYNC_LLM_MODELS,
)
from core.app import create_service_app
from core.config.testing import is_testing
from core.customers.task_names import CUSTOMER_AUTH_TG_POLL
from core.di import recipe
from core.identity.system_bootstrap import (
    ensure_system_company_exists,
)
from core.mail.task_names import MAIL_IDLE_SUPERVISOR, MAIL_SYNC_TICK
from core.scheduler import SchedulerService

NETWORKLE_RECONCILE_DAILY_SUMMARY_CRON = "0 * * * *"
TOOL_TAG_GROUPS_DESCRIBE_CRON = "0 3 * * *"
LLM_MODELS_SYNC_PAYLOAD_MARKER = "llm_models_background_sync"
PLATFORM_FREE_MODELS_SYNC_PAYLOAD_MARKER = "platform_free_models_background_sync"


async def ensure_platform_schedules(
    scheduler_service: SchedulerService, settings: SchedulerSettings
) -> None:
    if not is_testing():
        _ = await ensure_system_company_exists()
    config = settings.calendar_sync
    await ensure_cron_schedule(
        scheduler_service=scheduler_service,
        config_enabled=config.enabled,
        task_name=TASK_CALENDAR_SYNC_TICK.name,
        cron=config.cron,
        log_label="Calendar sync",
    )
    await ensure_cron_schedule(
        scheduler_service=scheduler_service,
        config_enabled=config.sync_meeting_reminder_enabled,
        task_name=TASK_CALENDAR_SYNC_MEETING_REMINDER_TICK.name,
        cron=config.sync_meeting_reminder_cron,
        log_label="Calendar Sync meeting reminder",
    )
    mail_sync_cfg = settings.mail_sync
    # In test stacks, individual fixtures own sync and IDLE. A periodic sweep
    # would race teardown and index personal mail after a binding is removed.
    # This lifecycle runs both in the HTTP service and in worker-hosted apps.
    schedule_mail = mail_sync_cfg.enabled and not is_testing()
    await ensure_cron_schedule(
        scheduler_service=scheduler_service,
        config_enabled=schedule_mail,
        task_name=MAIL_SYNC_TICK.name,
        cron=mail_sync_cfg.cron,
        log_label="Mail sync",
        run_now_on_start=True,
    )
    await ensure_cron_schedule(
        scheduler_service=scheduler_service,
        config_enabled=schedule_mail and mail_sync_cfg.idle_enabled,
        task_name=MAIL_IDLE_SUPERVISOR.name,
        cron=mail_sync_cfg.cron,
        log_label="Mail IDLE supervisor",
        run_now_on_start=False,
    )
    await ensure_cron_schedule(
        scheduler_service=scheduler_service,
        config_enabled=not is_testing(),
        task_name=TASK_CBR_RATE_REFRESH.name,
        cron=settings.billing.cbr_refresh_cron,
        log_label="CBR USD/RUB",
        run_now_on_start=True,
    )
    billing_cfg = settings.billing.span_settlement
    await ensure_cron_schedule(
        scheduler_service=scheduler_service,
        config_enabled=billing_cfg.enabled,
        task_name=TASK_SPAN_BILLING_SETTLEMENT_TICK.name,
        cron=billing_cfg.cron,
        log_label="Span billing settlement",
    )
    for spec, service in ((TASK_REFRESH_AI_BALANCES, "flows"), (TASK_REFRESH_SEARCH_BALANCES, "search")):
        await ensure_cron_schedule(
            scheduler_service=scheduler_service,
            target_service=service,
            config_enabled=not is_testing(),
            task_name=spec.name,
            cron="*/15 * * * *",
            log_label=spec.name,
            run_now_on_start=True,
        )
    await ensure_cron_schedule(
        scheduler_service=scheduler_service, config_enabled=not is_testing(), task_name=TASK_CONTRACT_ARCHIVE.name,
        cron="* * * * *", log_label="Contract archive",
    )
    await ensure_cron_schedule(
        scheduler_service=scheduler_service, config_enabled=not is_testing(), task_name=TASK_PAYMENT_INBOX.name,
        cron="* * * * *", log_label="Payment notifications",
    )
    await ensure_cron_schedule(
        scheduler_service=scheduler_service, config_enabled=not is_testing(), task_name=TASK_LEDGER_AUDIT.name,
        cron="17 2 * * *", log_label="Balance ledger audit",
    )
    await ensure_cron_schedule(
        scheduler_service=scheduler_service, config_enabled=not is_testing(), task_name=TASK_ROUTER_REVIEW_TICK.name,
        cron="* * * * *", log_label="Router receipt review",
    )
    payment_cfg = settings.payment_providers
    await ensure_cron_schedule(
        scheduler_service=scheduler_service,
        config_enabled=payment_cfg.sync_enabled,
        task_name=TASK_PAYMENT_SYNC_TICK.name,
        cron=payment_cfg.sync_cron,
        log_label="Payment sync",
    )
    await ensure_interval_schedule(
        scheduler_service=scheduler_service,
        config_enabled=not is_testing(),
        task_name=TASK_SYNC_LLM_MODELS.name,
        interval_seconds=3600,
        payload={"system_task": LLM_MODELS_SYNC_PAYLOAD_MARKER},
        log_label="LLM models sync",
        run_now_on_start=True,
    )
    await ensure_interval_schedule(
        scheduler_service=scheduler_service,
        config_enabled=(not is_testing()) and settings.llm.platform_free_pool.enabled,
        task_name=TASK_REFRESH_PLATFORM_FREE_MODELS.name,
        interval_seconds=settings.llm.platform_free_pool.refresh_interval_seconds,
        payload={"system_task": PLATFORM_FREE_MODELS_SYNC_PAYLOAD_MARKER},
        log_label="Platform free-pool sync",
        run_now_on_start=True,
    )
    await ensure_cron_schedule(
        scheduler_service=scheduler_service,
        config_enabled=settings.files.retention.purge_enabled,
        task_name=TASK_FILE_RETENTION_PURGE_TICK.name,
        cron=settings.files.retention.purge_cron,
        log_label="File retention purge",
    )
    await ensure_cron_schedule(
        scheduler_service=scheduler_service,
        config_enabled=not is_testing(),
        task_name=TASK_FILE_RETENTION_BACKFILL_TICK.name,
        cron=settings.files.retention.purge_cron,
        log_label="File retention backfill",
    )
    await ensure_cron_schedule(
        scheduler_service=scheduler_service,
        config_enabled=not is_testing(),
        task_name=TASK_PLATFORM_SCHEDULES_GC_TICK.name,
        cron="0 4 * * *",
        log_label="Platform schedules Redis GC",
    )
    # Тики склада: сверка леджера, GC захватов, min/max, плановый пересчёт.
    await ensure_interval_schedule(
        target_service="stock",
        payload={},
        scheduler_service=scheduler_service,
        config_enabled=not is_testing(),
        task_name=STOCK_RECONCILE_TICK.name,
        interval_seconds=3600,
        log_label="Stock reconcile",
    )
    await ensure_interval_schedule(
        target_service="stock",
        payload={},
        scheduler_service=scheduler_service,
        config_enabled=not is_testing(),
        task_name=STOCK_CLAIMS_GC_TICK.name,
        interval_seconds=900,
        log_label="Stock claims GC",
    )
    await ensure_interval_schedule(
        target_service="stock",
        payload={},
        scheduler_service=scheduler_service,
        config_enabled=not is_testing(),
        task_name=STOCK_REORDER_TICK.name,
        interval_seconds=3600,
        log_label="Stock reorder",
    )
    await ensure_interval_schedule(
        target_service="stock",
        payload={},
        scheduler_service=scheduler_service,
        config_enabled=not is_testing(),
        task_name=STOCK_CYCLE_COUNT_TICK.name,
        interval_seconds=21600,
        log_label="Stock cycle count",
    )
    await ensure_interval_schedule(
        target_service="stock",
        payload={},
        scheduler_service=scheduler_service,
        config_enabled=not is_testing(),
        task_name=STOCK_LANE_RELAY_TICK.name,
        interval_seconds=60,
        log_label="Stock lane relay",
    )
    await ensure_interval_schedule(
        target_service="stock",
        payload={},
        scheduler_service=scheduler_service,
        config_enabled=not is_testing(),
        task_name=STOCK_LANE_GC_TICK.name,
        interval_seconds=86400,
        log_label="Stock lane commit GC",
    )
    if not is_testing():
        await ensure_interval_schedule(
            scheduler_service=scheduler_service,
            config_enabled=True,
            task_name=TASK_REDIS_INVENTORY_TICK.name,
            interval_seconds=settings.database.redis_inventory_interval_seconds,
            payload={},
            log_label="Redis inventory metrics",
            run_now_on_start=True,
        )
        await ensure_interval_schedule(
            scheduler_service=scheduler_service,
            config_enabled=True,
            task_name=TASK_REALTIME_PRESENCE_TICK.name,
            interval_seconds=60,
            payload={},
            log_label="WebSocket presence metrics",
            run_now_on_start=True,
        )
    await ensure_interval_schedule(
        scheduler_service=scheduler_service,
        config_enabled=not is_testing(),
        task_name=TASK_A2A_PENDING_SWEEP_TICK.name,
        interval_seconds=60,
        payload={},
        log_label="A2A pending calls sweep",
    )
    await ensure_interval_schedule(
        scheduler_service=scheduler_service,
        config_enabled=not is_testing(),
        task_name=TASK_CLIENT_TOOLS_DEADLINE_TICK.name,
        interval_seconds=30,
        payload={},
        log_label="Client tools deadline sweep",
    )
    await ensure_cron_schedule(
        scheduler_service=scheduler_service,
        config_enabled=settings.mcp_catalog.enabled and not is_testing(),
        task_name=TASK_MCP_CATALOG_CRAWL.name,
        cron=settings.mcp_catalog.crawl_cron,
        log_label="MCP catalog crawl",
        run_now_on_start=settings.mcp_catalog.crawl_run_on_start,
    )
    await ensure_cron_schedule(
        scheduler_service=scheduler_service,
        config_enabled=settings.mcp_catalog.enabled
        and settings.mcp_catalog.auto_provision != "disabled"
        and not is_testing(),
        task_name=TASK_MCP_CATALOG_RESYNC_TOOLS.name,
        cron=settings.mcp_catalog.resync_tools_cron,
        log_label="MCP catalog resync tools",
    )
    await ensure_cron_schedule(
        scheduler_service=scheduler_service,
        config_enabled=not is_testing(),
        task_name=TASK_TOOL_TAG_GROUPS_DESCRIBE_TICK.name,
        cron=TOOL_TAG_GROUPS_DESCRIBE_CRON,
        log_label="Tool tag groups describe",
    )
    cfg = settings.rag.ttl
    await ensure_cron_schedule(
        target_service="rag",
        scheduler_service=scheduler_service,
        config_enabled=cfg.cleanup_enabled,
        task_name=RAG_CLEANUP_EXPIRED_DOCUMENTS_TICK.name,
        cron=cfg.cleanup_cron,
        log_label="RAG TTL cleanup",
    )
    await ensure_cron_schedule(
        target_service="rag",
        scheduler_service=scheduler_service,
        config_enabled=cfg.reembed_enabled,
        task_name=RAG_REEMBED_STALE_DOCUMENTS_TICK.name,
        cron=cfg.reembed_cron,
        log_label="RAG reembed stale",
    )
    await ensure_cron_schedule(
        target_service="rag",
        scheduler_service=scheduler_service,
        config_enabled=cfg.orphan_cleanup_enabled,
        task_name=RAG_CLEANUP_ORPHAN_COMPANY_CHUNKS_TICK.name,
        cron=cfg.orphan_cleanup_cron,
        log_label="RAG orphan company chunks cleanup",
    )
    if not is_testing():
        await ensure_cron_schedule(
            target_service="networkle",
            scheduler_service=scheduler_service,
            config_enabled=True,
            task_name=NETWORKLE_REFRESH_MEMORY_BANKS.name,
            cron=settings.memory_bank_refresh_cron,
            log_label="NETWORKLE memory banks",
            run_now_on_start=True,
        )
    await ensure_cron_schedule(
        target_service="networkle",
        scheduler_service=scheduler_service,
        config_enabled=True,
        task_name=NETWORKLE_RECONCILE_DAILY_SUMMARY.name,
        cron=NETWORKLE_RECONCILE_DAILY_SUMMARY_CRON,
        log_label="NETWORKLE daily summary reconcile",
    )
    await ensure_cron_schedule(
        scheduler_service=scheduler_service,
        config_enabled=not is_testing(),
        task_name=GEO_OSM_SYNC_TICK.name,
        cron="25 3 * * *",
        log_label="Geo OSM sync",
    )
    await ensure_cron_schedule(
        scheduler_service=scheduler_service,
        config_enabled=not is_testing(),
        task_name=GEO_TILES_SYNC.name,
        cron="40 4 * * 0",
        log_label="Geo tiles sync",
    )
    await ensure_cron_schedule(
        scheduler_service=scheduler_service,
        config_enabled=not is_testing(),
        task_name=GEO_ENRICH_TICK.name,
        cron="*/5 * * * *",
        log_label="Geo enrich drain",
    )
    await ensure_cron_schedule(
        scheduler_service=scheduler_service,
        config_enabled=not is_testing(),
        task_name=GEO_GAR_SYNC.name,
        cron="30 5 * * 0",
        log_label="Geo GAR sync",
    )
    await ensure_cron_schedule(
        scheduler_service=scheduler_service,
        config_enabled=not is_testing(),
        task_name=GEO_NSPD_CRAWL.name,
        cron="17 * * * *",
        log_label="Geo NSPD crawl",
    )
    await ensure_cron_schedule(
        scheduler_service=scheduler_service,
        config_enabled=not is_testing(),
        task_name=GEO_DATAMOS_SYNC.name,
        cron="50 4 * * *",
        log_label="Geo data.mos.ru sync",
    )
    await ensure_cron_schedule(
        scheduler_service=scheduler_service,
        config_enabled=not is_testing(),
        task_name=GEO_OVERTURE_SYNC.name,
        cron="0 6 1 * *",
        log_label="Geo Overture sync",
    )
    await ensure_cron_schedule(
        scheduler_service=scheduler_service,
        config_enabled=not is_testing(),
        task_name=GEO_OSM_DIFF_TICK.name,
        cron="10 4 * * *",
        log_label="Geo OSM diff tick",
    )
    # Telegram getUpdates-поллинг customer-auth: минутный тик, сам таска
    # держит long-poll до 55 с; при живом поллере тик сразу выходит по lock.
    await ensure_cron_schedule(
        scheduler_service=scheduler_service,
        config_enabled=not is_testing(),
        task_name=CUSTOMER_AUTH_TG_POLL.name,
        cron="* * * * *",
        log_label="Customer auth Telegram poll",
    )
    if not is_testing():
        await ensure_search_crawl_schedules(scheduler_service=scheduler_service)


app = create_service_app(
    "scheduler",
    SchedulerSettings,
    SchedulerDi,
    database="shared_url",
    operations=SCHEDULER_OPERATIONS,
    lifecycle=(recipe(ensure_platform_schedules),),
    routers=[api_v1_router],
    cors_origins=["*"],
    title="Platform Scheduler",
    description="Единый cron/control-plane для всех сервисов",
    api_version="v1",
    documentation_gateway_prefix="scheduler",
)


if __name__ == "__main__":
    from core.app.server import serve

    serve("scheduler", "apps.scheduler.main:app", get_scheduler_settings())
