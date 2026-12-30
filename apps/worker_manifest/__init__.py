"""TaskIQ queues and entry points for the local stack, test stack and broker wiring."""

from dataclasses import dataclass
from types import MappingProxyType


@dataclass(frozen=True, slots=True)
class Worker:
    service: str
    target: str
    modules: tuple[str, ...]


WORKERS = MappingProxyType(
    {
        "flows_worker": Worker(
            "flows_worker", "apps.flows.worker:worker_app",
            # Lightweight producer declarations for opted-in A2A progress callbacks.
            ("apps.flows.src.tasks", "apps.networkle.tasks.task_names"),
        ),
        "idle": Worker("idle_worker", "apps.idle.worker:worker_app", ("apps.idle.tasks",)),
        "a2a_push": Worker(
            "a2a_push_worker",
            "apps.idle.worker_a2a_push:worker_app",
            ("apps.idle.tasks.push_notification_tasks",),
        ),
        "rag": Worker("rag_worker", "apps.rag.worker:worker_app", ("apps.rag.tasks",)),
        "networkle": Worker(
            "networkle_worker",
            "apps.networkle.worker:worker_app",
            (
                "apps.networkle.tasks.analysis_tasks",
                "apps.networkle.tasks.draft_repair_tasks",
                "apps.networkle.tasks.knowledge_import_tasks",
                "apps.networkle.tasks.memory_bank_tasks",
                "apps.networkle.tasks.namespace_integration_tasks",
                "apps.networkle.tasks.note_markdown_tasks",
                "apps.networkle.tasks.scheduled_integration_sync_tasks",
                "apps.networkle.tasks.suggest_tasks",
            ),
        ),
        "networkle_summary": Worker(
            "networkle_summary_worker",
            "apps.networkle.worker_summary:worker_app",
            ("apps.networkle.tasks.daily_summary_tasks",),
        ),
        "sync": Worker(
            "sync_worker",
            "apps.sync.worker:worker_app",
            ("apps.sync.realtime.tasks", "apps.sync.realtime.notification_tasks"),
        ),
        "search": Worker("search_worker", "apps.search.worker:worker_app", ("apps.search.tasks",)),
        "stock": Worker("stock_worker", "apps.stock.worker:worker_app", ("apps.stock.tasks",)),
        "shop": Worker("shop_worker", "apps.shop.worker:worker_app", ("apps.shop.tasks",)),
        "geo": Worker("geo_worker", "apps.geo.worker:worker_app", ("apps.geo.tasks",)),
    }
)


def all_queues() -> tuple[str, ...]:
    return tuple(WORKERS)
