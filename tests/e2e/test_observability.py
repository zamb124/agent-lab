"""Host-local platform operations, real Router, PostgreSQL, Loki, Alloy, Tempo and Grafana."""

import asyncio
import logging

import httpx2
import pytest
import yaml

from core.ai.inference import invoke
from core.config import get_settings
from core.config.models import TracingConfig
from core.logging.setup import create_loki_handler
from core.tracing import setup_tracing
from core.tracing.models import Span
from core.tracing.operation_span import traced_operation
from core.tracing.provider import is_tracing_enabled, set_tracing_enabled
from tests.fixtures.grafana import ALERTS_DIR, load_dashboards
from tests.fixtures.test_database_env import TEST_DATABASE_ENV

_LOKI = "http://127.0.0.1:3110/loki/api/v1"
_OPERATION = "inference.catalog.discovery"
_SERVICE = "router-acceptance"


async def test_grafana_provisioning() -> None:
    async with httpx2.AsyncClient(base_url="http://127.0.0.1:3010", trust_env=False, timeout=10) as client:
        health = await client.get("/api/health")
        assert health.status_code == 200 and health.json()["database"] == "ok"
        dashboards = await client.get("/api/search", params={"type": "dash-db"})
        assert dashboards.status_code == 200
        actual = {item["uid"]: item["title"] for item in dashboards.json()}
        expected = load_dashboards()
        assert expected
        for dashboard in expected.values():
            assert actual[str(dashboard["uid"])] == dashboard["title"]

        alerts = await client.get("/api/v1/provisioning/alert-rules")
        assert alerts.status_code == 200
        manifest = yaml.safe_load((ALERTS_DIR / "alert-rules.yaml").read_text(encoding="utf-8"))
        rules = {rule["uid"] for group in manifest["groups"] for rule in group["rules"]}
        assert rules and rules <= {item["uid"] for item in alerts.json()}


async def _catalog_trace() -> str:
    # The caller runs on the host, outside Alloy's Docker stdout collection.
    # Attach only the operation mirror for this request, never the root logger.
    mirror = logging.getLogger("core.tracing.operation_log_mirror")
    handler = create_loki_handler(f"{_LOKI}/push", _SERVICE)
    mirror.addHandler(handler)
    enabled = is_tracing_enabled()
    try:
        set_tracing_enabled(False)
        setup_tracing(TracingConfig(
            enabled=True, service_name=_SERVICE,
            otlp_endpoint=TEST_DATABASE_ENV["TRACING__OTLP_ENDPOINT"],
        ))
        async with traced_operation(_OPERATION, operation_category="inference") as span:
            response = await invoke("models", {"model": "catalog"}, timeout=10, purpose="discovery")
            assert response.status_code == 200
            assert isinstance(response.json()["data"], list)
            context = span.get_span_context()
            assert context.is_valid
            return format(context.trace_id, "032x")
    finally:
        set_tracing_enabled(enabled)
        mirror.removeHandler(handler)
        await asyncio.to_thread(handler.close)


@pytest.mark.timeout(80)
async def test_observability_pipeline_e2e(inference_service: None, frontend_service: None) -> None:
    _ = inference_service, frontend_service
    assert get_settings().tracing.postgres_enabled
    trace_id = await _catalog_trace()
    rows = await Span.list_for_trace_by_start_time_asc(trace_id)
    assert [(row.operation_name, row.status) for row in rows] == [(_OPERATION, "OK")]
    query = (
        f'{{service="{_SERVICE}"}} | json | message="operation_finished" '
        f'| trace_id="{trace_id}" | operation_name="{_OPERATION}" | operation_status="ok"'
    )
    async with httpx2.AsyncClient(timeout=5, trust_env=False) as client:
        async with asyncio.timeout(45):
            while True:
                logs = await client.get(f"{_LOKI}/query_range", params={"query": query})
                assert logs.status_code == 200
                trace = await client.get(
                    f"http://127.0.0.1:3210/api/traces/{trace_id}", headers={"Accept": "application/json"},
                )
                assert trace.status_code in (200, 404)
                if trace.status_code == 200 and logs.json()["data"]["result"]:
                    assert _OPERATION in trace.text
                    break
                await asyncio.sleep(1)
