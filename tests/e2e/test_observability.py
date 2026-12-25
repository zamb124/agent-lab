"""Host-local platform operations, real Router, PostgreSQL, Loki, Alloy, Tempo and Grafana."""

import asyncio
import subprocess
import sys
from pathlib import Path

import httpx2
import pytest
import yaml

from core.config import get_settings
from core.tracing.models import Span
from tests.fixtures.grafana import ALERTS_DIR, load_dashboards
from tests.fixtures.observability_probe import LOKI, OPERATION, SERVICE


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


@pytest.fixture
def catalog_trace(tmp_path: Path, inference_service: None, frontend_service: None) -> str:
    # structlog caches the worker's WARNING filter on first use. Both the INFO
    # mirror and the OTel exporter must be independent of earlier tests.
    _ = inference_service, frontend_service
    result = tmp_path / "trace-id"
    _ = subprocess.run(
        [sys.executable, "-m", "tests.fixtures.observability_probe", str(result)],
        check=True, timeout=30,
    )
    return result.read_text()


@pytest.mark.timeout(80)
async def test_observability_pipeline_e2e(catalog_trace: str) -> None:
    assert get_settings().tracing.postgres_enabled
    trace_id = catalog_trace
    rows = await Span.list_for_trace_by_start_time_asc(trace_id)
    assert [(row.operation_name, row.status) for row in rows] == [(OPERATION, "OK")]
    query = (
        f'{{service="{SERVICE}"}} | json | message="operation_finished" '
        f'| trace_id="{trace_id}" | operation_name="{OPERATION}" | operation_status="ok"'
    )
    async with httpx2.AsyncClient(timeout=5, trust_env=False) as client:
        async with asyncio.timeout(45):
            while True:
                logs = await client.get(f"{LOKI}/query_range", params={"query": query})
                assert logs.status_code == 200
                trace = await client.get(
                    f"http://127.0.0.1:3210/api/traces/{trace_id}", headers={"Accept": "application/json"},
                )
                assert trace.status_code in (200, 404)
                if trace.status_code == 200 and logs.json()["data"]["result"]:
                    assert OPERATION in trace.text
                    break
                await asyncio.sleep(1)
