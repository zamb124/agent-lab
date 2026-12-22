"""NetWorkle summary worker (очередь ``networkle_summary``).

Запуск: taskiq worker apps.networkle.worker_summary:worker_app
"""

# ruff: noqa: E402, I001

from apps.networkle.config import NetworkleSettings
from core.config import set_settings
from core.config.loader import load_merged_config
from core.files.urls import resolve_files_route_segment, set_files_route_segment
from core.tasks.logging_init import setup_worker_logging_early

_networkle_summary_worker_settings = NetworkleSettings.model_validate(
    load_merged_config(service_name="networkle", silent=True)
)
setup_worker_logging_early("networkle_summary_worker", logging_config=_networkle_summary_worker_settings.logging)
set_settings(_networkle_summary_worker_settings)
set_files_route_segment(resolve_files_route_segment("networkle_summary_worker"))

import importlib

from apps.networkle.di import NetworkleDi
from apps.worker_manifest.runtime import wire_worker
from core.tasks.worker_bootstrap import build_worker

_ = importlib.import_module("apps.networkle.events")

broker = wire_worker("networkle_summary")
worker_app = build_worker(
    broker,
    service_name="networkle_summary_worker",
    queue="networkle_summary",
    settings=_networkle_summary_worker_settings,
    di_class=NetworkleDi,
    database="networkle_url",
)

__all__ = ["worker_app"]
