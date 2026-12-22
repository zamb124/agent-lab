"""
Тесты для Traces API flows после перехода на Tempo.

TempoClient подменяется на границе DI.
"""


import pytest

from tests.flows.fixtures.observability import SAMPLE_SPANS, MockTempoClient, observability_di


class TestTracesTempoApiByTrace:
    """GET /flows/api/v1/traces/trace/{trace_id}"""

    @pytest.mark.asyncio
    async def test_returns_spans_tree(self, client, app, auth_headers_system, di):
        with observability_di(app, di, tempo_client=MockTempoClient(spans=SAMPLE_SPANS)):
            resp = await client.get(
                "/flows/api/v1/traces/trace/trace001",
                headers=auth_headers_system,
            )
            assert resp.status_code == 200
            body = resp.json()
            assert body["trace_id"] == "trace001"
            assert body["spans_count"] == 1
            assert isinstance(body["spans"], list)
            assert len(body["spans"]) == 1
            assert body["spans"][0]["operation_name"] == "flow.run"

    @pytest.mark.asyncio
    async def test_returns_503_when_tempo_unavailable(self, client, app, auth_headers_system, di):
        with observability_di(app, di, tempo_client=MockTempoClient(raise_error=True)):
            resp = await client.get(
                "/flows/api/v1/traces/trace/trace001",
                headers=auth_headers_system,
            )
            assert resp.status_code == 503
            assert resp.json()["error_code"] == "unavailable"

    @pytest.mark.asyncio
    async def test_returns_empty_spans_when_not_found(self, client, app, auth_headers_system, di):
        with observability_di(app, di, tempo_client=MockTempoClient(spans=[])):
            resp = await client.get(
                "/flows/api/v1/traces/trace/nonexistent",
                headers=auth_headers_system,
            )
            assert resp.status_code == 200
            body = resp.json()
            assert body["spans_count"] == 0
            assert body["spans"] == []


class TestTracesTempoApiBySession:
    """GET /flows/api/v1/traces/session/{session_id}"""

    @pytest.mark.asyncio
    async def test_returns_spans_tree_via_search_then_get(self, client, app, auth_headers_system, di):
        with observability_di(app, di, tempo_client=MockTempoClient(spans=SAMPLE_SPANS, search_ids=['trace001'])):
            resp = await client.get(
                "/flows/api/v1/traces/session/my_flow%3Actx1",
                headers=auth_headers_system,
            )
            assert resp.status_code == 200
            body = resp.json()
            assert body["session_id"] == "my_flow:ctx1"
            assert body["spans_count"] == 1

    @pytest.mark.asyncio
    async def test_returns_503_when_tempo_unavailable(self, client, app, auth_headers_system, di):
        with observability_di(app, di, tempo_client=MockTempoClient(raise_error=True)):
            resp = await client.get(
                "/flows/api/v1/traces/session/my_flow%3Actx1",
                headers=auth_headers_system,
            )
            assert resp.status_code == 503
            assert resp.json()["error_code"] == "unavailable"


class TestTracesTempoApiByTask:
    """GET /flows/api/v1/traces/task/{task_id}"""

    @pytest.mark.asyncio
    async def test_returns_spans_tree(self, client, app, auth_headers_system, di):
        with observability_di(app, di, tempo_client=MockTempoClient(spans=SAMPLE_SPANS, search_ids=['trace001'])):
            resp = await client.get(
                "/flows/api/v1/traces/task/task001",
                headers=auth_headers_system,
            )
            assert resp.status_code == 200
            body = resp.json()
            assert body["task_id"] == "task001"
            assert body["spans_count"] == 1
