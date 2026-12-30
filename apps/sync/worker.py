"""Sync Worker (очередь ``sync``).

Запуск: taskiq worker apps.sync.worker:worker_app
"""

# ruff: noqa: E402, I001

from apps.sync.config import SyncSettings
from core.config import set_settings
from core.config.loader import load_merged_config
from core.files.urls import resolve_files_route_segment, set_files_route_segment
from core.tasks.logging_init import setup_worker_logging_early

_sync_worker_settings = SyncSettings.model_validate(
    load_merged_config(service_name="sync_worker", silent=True)
)
setup_worker_logging_early("sync_worker", logging_config=_sync_worker_settings.logging)
set_settings(_sync_worker_settings)
set_files_route_segment(resolve_files_route_segment("sync_worker"))

from apps.sync.di import SyncDi
from apps.sync.services.support_registration import support_lifecycle
from core.di import recipe
from apps.worker_manifest.runtime import wire_worker
from core.tasks.worker_bootstrap import build_worker

broker = wire_worker("sync")
worker_app = build_worker(
    broker,
    service_name="sync_worker",
    queue="sync",
    settings=_sync_worker_settings,
    di_class=SyncDi,
    database="sync_url",
    lifecycle=(recipe(support_lifecycle),),
)

__all__ = ["worker_app"]
