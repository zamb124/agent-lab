"""One real catalog request with its own structlog cache and OTLP exporter."""

import asyncio
import sys
from pathlib import Path

from core.ai.inference import invoke
from core.config import get_settings
from core.config.models import TracingConfig
from core.db.migration_manifest import bootstrap_migration_registry
from core.db.oxyde_runtime import oxyde_databases
from core.logging.setup import setup_logging
from core.tracing import setup_tracing
from core.tracing.operation_span import traced_operation
from tests.fixtures.test_database_env import TEST_DATABASE_ENV, configure_test_process

LOKI = "http://127.0.0.1:3110/loki/api/v1"
OPERATION = "inference.catalog.discovery"
SERVICE = "router-acceptance"


async def _catalog_trace() -> str:
    configure_test_process()
    settings = get_settings()
    setup_logging(SERVICE, settings.logging.model_copy(update={
        "level": "INFO", "loki_enabled": True, "loki_url": f"{LOKI}/push",
    }))
    setup_tracing(TracingConfig(
        enabled=True, service_name=SERVICE,
        otlp_endpoint=TEST_DATABASE_ENV["TRACING__OTLP_ENDPOINT"],
    ))
    bootstrap_migration_registry()
    shared = str(settings.database.shared_url)
    async with oxyde_databases(default_url=shared, shared_url=shared):
        async with traced_operation(OPERATION, operation_category="inference") as span:
            response = await invoke("models", {"model": "catalog"}, timeout=10, purpose="discovery")
            assert response.status_code == 200
            assert isinstance(response.json()["data"], list)
            context = span.get_span_context()
            assert context.is_valid
            return format(context.trace_id, "032x")


if __name__ == "__main__":
    _ = Path(sys.argv[1]).write_text(asyncio.run(_catalog_trace()))
