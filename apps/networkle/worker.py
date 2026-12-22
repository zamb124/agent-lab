"""NetWorkle Worker (очередь ``networkle``).

Запуск: taskiq worker apps.networkle.worker:worker_app
"""

# ruff: noqa: E402, I001

from apps.networkle.config import NetworkleSettings
from core.config import set_settings
from core.config.loader import load_merged_config
from core.files.urls import resolve_files_route_segment, set_files_route_segment
from core.tasks.logging_init import setup_worker_logging_early

_networkle_worker_settings = NetworkleSettings.model_validate(load_merged_config(service_name="networkle", silent=True))
setup_worker_logging_early("networkle_worker", logging_config=_networkle_worker_settings.logging)
set_settings(_networkle_worker_settings)
set_files_route_segment(resolve_files_route_segment("networkle_worker"))

import importlib

from apps.networkle.services.task_service import TaskService
from apps.networkle.di import NetworkleDi
from apps.worker_manifest.runtime import wire_worker
from core.di import recipe
from core.files.reader.lifecycle import configure_file_reader
from core.logging import get_logger
from core.tasks.worker_bootstrap import build_worker

logger = get_logger(__name__)

_ = importlib.import_module("apps.networkle.events")


async def reconcile_networkle_worker_tasks(task_service: TaskService) -> None:
    reconciled = await task_service.reconcile_stale_worker_tasks()
    if reconciled:
        logger.warning(
            "worker.reconcile_stale_networkle_tasks",
            service="networkle_worker",
            reconciled=reconciled,
        )


broker = wire_worker("networkle")
worker_app = build_worker(
    broker,
    service_name="networkle_worker",
    queue="networkle",
    settings=_networkle_worker_settings,
    di_class=NetworkleDi,
    database="networkle_url",
    lifecycle=(recipe(configure_file_reader), recipe(reconcile_networkle_worker_tasks)),
)

__all__ = ["worker_app"]
