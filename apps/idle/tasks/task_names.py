"""Declaration-модуль idle задач (очередь ``idle``).

Лёгкий: только объявления. Импортируется и producer'ами (для ``enqueue``),
и impl-модулями (для ``@platform_task``). Почтовые задачи объявлены в
``core/mail/task_names.py``, задачи AI model catalog — в ``core/ai/task_names.py``.
"""

from core.tasks import declare_task

TASK_PUSH_NOTIFICATION_SEND = declare_task(
    "push_notification_send", queue="a2a_push", retry=True, max_retries=5
)
TASK_SEND_TASK_UPDATE = declare_task(
    "send_task_update", queue="a2a_push", retry=True, max_retries=3
)

TASK_CONTRACT_ARCHIVE = declare_task("contract_archive", queue="idle", scheduled=True)
TASK_INIT_NEW_COMPANY = declare_task(
    "company_init_new_company", queue="idle", retry=True, max_retries=3
)
TASK_INIT_SYSTEM_COMPANY = declare_task(
    "company_init_system", queue="idle", retry=True, max_retries=3
)

TASK_PAYMENT_SYNC_TICK = declare_task("payment_sync_tick", queue="idle", scheduled=True)
TASK_LEDGER_AUDIT = declare_task("ledger_audit", queue="idle", scheduled=True)
TASK_PAYMENT_INBOX = declare_task("payment_inbox", queue="idle", scheduled=True)
TASK_CBR_RATE_REFRESH = declare_task("cbr_rate_refresh", queue="idle", scheduled=True)

TASK_CALENDAR_SYNC_TICK = declare_task("calendar_sync_tick", queue="idle", scheduled=True)
TASK_CALENDAR_SYNC_MEETING_REMINDER_TICK = declare_task(
    "calendar_sync_meeting_reminder_tick", queue="idle", scheduled=True
)

TASK_ROUTER_REVIEW_TICK = declare_task("router_review_tick", queue="idle", scheduled=True)
TASK_SPAN_BILLING_SETTLEMENT_TICK = declare_task(
    "span_billing_settlement_tick", queue="idle", scheduled=True
)
TASK_SPAN_BILLING_SETTLE = declare_task("span_billing_settle", queue="idle", retry=True)

TASK_FILE_RETENTION_PURGE_TICK = declare_task(
    "file_retention_purge_tick", queue="idle", scheduled=True
)
TASK_FILE_RETENTION_BACKFILL_TICK = declare_task(
    "file_retention_backfill_tick", queue="idle", scheduled=True
)
TASK_STORAGE_MIGRATION_TICK = declare_task(
    "storage_migration_tick", queue="idle", retry=True, max_retries=3
)

TASK_PLATFORM_SCHEDULES_GC_TICK = declare_task(
    "platform_schedules_gc_tick", queue="idle", scheduled=True
)

TASK_REDIS_INVENTORY_TICK = declare_task("redis_inventory_tick", queue="idle", scheduled=True)

TASK_REALTIME_PRESENCE_TICK = declare_task("realtime_presence_tick", queue="idle", scheduled=True)

TASK_A2A_PENDING_SWEEP_TICK = declare_task("a2a_pending_sweep_tick", queue="idle", scheduled=True)

TASK_A2A_CALL_FINISHED = declare_task("a2a_call_finished", queue="idle")

TASK_NAMESPACE_PERSONAL_BACKFILL = declare_task("namespace_personal_backfill", queue="idle")

__all__ = [
    "TASK_A2A_CALL_FINISHED",
    "TASK_A2A_PENDING_SWEEP_TICK",
    "TASK_CALENDAR_SYNC_MEETING_REMINDER_TICK",
    "TASK_CALENDAR_SYNC_TICK",
    "TASK_FILE_RETENTION_BACKFILL_TICK",
    "TASK_FILE_RETENTION_PURGE_TICK",
    "TASK_CONTRACT_ARCHIVE",
    "TASK_INIT_NEW_COMPANY",
    "TASK_INIT_SYSTEM_COMPANY",
    "TASK_NAMESPACE_PERSONAL_BACKFILL",
    "TASK_LEDGER_AUDIT",
    "TASK_PAYMENT_INBOX",
    "TASK_PAYMENT_SYNC_TICK",
    "TASK_PLATFORM_SCHEDULES_GC_TICK",
    "TASK_PUSH_NOTIFICATION_SEND",
    "TASK_REALTIME_PRESENCE_TICK",
    "TASK_REDIS_INVENTORY_TICK",
    "TASK_ROUTER_REVIEW_TICK",
    "TASK_SEND_TASK_UPDATE",
    "TASK_SPAN_BILLING_SETTLEMENT_TICK",
    "TASK_STORAGE_MIGRATION_TICK",
]
