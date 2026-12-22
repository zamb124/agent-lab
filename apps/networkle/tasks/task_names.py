"""Declaration-модуль NetWorkle задач (очереди ``networkle`` и ``networkle_summary``).

Лёгкий: только объявления TaskSpec. Импортируется и producer'ами (для ``enqueue``),
и impl-модулями (для ``@platform_task``).

Единственный источник имён задач NetWorkle — этот модуль. Для schedule API
используйте ``SPEC.name`` напрямую (без ``*_TASK_NAME``-обёрток).
"""

from core.tasks import declare_task

NETWORKLE_PROCESS_NOTE = declare_task("networkle_process_note", queue="networkle")
NETWORKLE_RUN_KNOWLEDGE_IMPORT = declare_task("networkle_run_knowledge_import", queue="networkle")
NETWORKLE_RUN_NAMESPACE_INTEGRATION_JOB = declare_task(
    "networkle_run_namespace_integration_job", queue="networkle"
)
NETWORKLE_REPAIR_NOTE_ANALYSIS_DRAFT = declare_task(
    "networkle_repair_note_analysis_draft", queue="networkle"
)
NETWORKLE_FORMAT_NOTE_DESCRIPTION_MARKDOWN = declare_task(
    "networkle_format_note_description_markdown", queue="networkle"
)
NETWORKLE_REBUILD_DAILY_SUMMARY = declare_task(
    "networkle_rebuild_daily_summary", queue="networkle_summary"
)
NETWORKLE_REBUILD_PERIOD_SUMMARY = declare_task(
    "networkle_rebuild_period_summary", queue="networkle_summary"
)

NETWORKLE_RECONCILE_DAILY_SUMMARY = declare_task(
    "networkle_reconcile_daily_summary", queue="networkle_summary", scheduled=True
)
NETWORKLE_GENERATE_NAMESPACE_SUGGESTS = declare_task(
    "networkle_generate_namespace_suggests_tick",
    queue="networkle",
    scheduled=True,
    retry=True,
    max_retries=3,
)
NETWORKLE_REFRESH_MEMORY_BANKS = declare_task(
    "networkle_refresh_memory_banks", queue="networkle", scheduled=True, retry=True, max_retries=2
)
NETWORKLE_REEMBED_STALE_DOCUMENTS = declare_task(
    "networkle_reembed_stale_documents_tick",
    queue="networkle",
    scheduled=True,
    retry=True,
    max_retries=2,
)
SCHEDULED_NAMESPACE_INTEGRATION_UNIFIED_SYNC = declare_task(
    "scheduled_namespace_integration_unified_sync",
    queue="networkle",
    scheduled=True,
    retry=True,
    max_retries=2,
)

__all__ = [
    "NETWORKLE_FORMAT_NOTE_DESCRIPTION_MARKDOWN",
    "NETWORKLE_GENERATE_NAMESPACE_SUGGESTS",
    "NETWORKLE_PROCESS_NOTE",
    "NETWORKLE_REBUILD_DAILY_SUMMARY",
    "NETWORKLE_REBUILD_PERIOD_SUMMARY",
    "NETWORKLE_RECONCILE_DAILY_SUMMARY",
    "NETWORKLE_REEMBED_STALE_DOCUMENTS",
    "NETWORKLE_REFRESH_MEMORY_BANKS",
    "NETWORKLE_REPAIR_NOTE_ANALYSIS_DRAFT",
    "NETWORKLE_RUN_KNOWLEDGE_IMPORT",
    "NETWORKLE_RUN_NAMESPACE_INTEGRATION_JOB",
    "SCHEDULED_NAMESPACE_INTEGRATION_UNIFIED_SYNC",
]
