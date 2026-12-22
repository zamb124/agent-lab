"""
Тесты для API логов flows: by-trace, by-session, by-request, by-span, by-user.

Loki-клиент подменяется на границе DI.
"""


import pytest

from tests.flows.fixtures.observability import SAMPLE_LOG_ENTRIES, MockLokiClient, observability_di


@pytest.fixture
def loki_entries():
    return SAMPLE_LOG_ENTRIES


class TestLogsByTraceApi:
    """GET /flows/api/v1/observability/logs/by-trace/{trace_id}"""

    @pytest.mark.asyncio
    async def test_returns_entries_when_loki_configured(
        self, client, app, auth_headers_system, loki_entries,
    di):
        with observability_di(app, di, loki_client=MockLokiClient(entries=loki_entries)):
            resp = await client.get(
                "/flows/api/v1/observability/logs/by-trace/abc123",
                headers=auth_headers_system,
            )
            assert resp.status_code == 200
            body = resp.json()
            assert body["trace_id"] == "abc123"
            assert body["count"] == 1
            assert len(body["entries"]) == 1
            assert body["entries"][0]["message"] == "flow started"

    @pytest.mark.asyncio
    async def test_returns_503_when_loki_not_configured(self, client, app, auth_headers_system, di):
        with observability_di(app, di, loki_client=MockLokiClient(configured=False)):
            resp = await client.get(
                "/flows/api/v1/observability/logs/by-trace/abc123",
                headers=auth_headers_system,
            )
            assert resp.status_code == 503

    @pytest.mark.asyncio
    async def test_returns_503_when_loki_unavailable(self, client, app, auth_headers_system, di):
        with observability_di(app, di, loki_client=MockLokiClient(raise_error=True)):
            resp = await client.get(
                "/flows/api/v1/observability/logs/by-trace/abc123",
                headers=auth_headers_system,
            )
            assert resp.status_code == 503
            body = resp.json()
            assert body["error_code"] == "unavailable"
            assert "Loki is unavailable" in body["error_detail"] or "Loki недоступен" in body["error_detail"]

    @pytest.mark.asyncio
    async def test_limit_exceeding_max_returns_422(self, client, app, auth_headers_system, di):
        with observability_di(app, di, loki_client=MockLokiClient()):
            resp = await client.get(
                "/flows/api/v1/observability/logs/by-trace/abc123?limit=9999",
                headers=auth_headers_system,
            )
            assert resp.status_code == 422


class TestLogsBySessionApi:
    """GET /flows/api/v1/observability/logs/by-session/{session_id}"""

    @pytest.mark.asyncio
    async def test_returns_entries_when_loki_configured(
        self, client, app, auth_headers_system, loki_entries,
    di):
        with observability_di(app, di, loki_client=MockLokiClient(entries=loki_entries)):
            resp = await client.get(
                "/flows/api/v1/observability/logs/by-session/my_flow%3Actx1",
                headers=auth_headers_system,
            )
            assert resp.status_code == 200
            body = resp.json()
            assert body["session_id"] == "my_flow:ctx1"
            assert body["count"] == 1

    @pytest.mark.asyncio
    async def test_returns_503_when_loki_not_configured(self, client, app, auth_headers_system, di):
        with observability_di(app, di, loki_client=MockLokiClient(configured=False)):
            resp = await client.get(
                "/flows/api/v1/observability/logs/by-session/my_flow%3Actx1",
                headers=auth_headers_system,
            )
            assert resp.status_code == 503


class TestLogsByRequestApi:
    """GET /flows/api/v1/observability/logs/by-request/{request_id}"""

    @pytest.mark.asyncio
    async def test_returns_entries(self, client, app, auth_headers_system, loki_entries, di):
        with observability_di(app, di, loki_client=MockLokiClient(entries=loki_entries)):
            resp = await client.get(
                "/flows/api/v1/observability/logs/by-request/req-1",
                headers=auth_headers_system,
            )
            assert resp.status_code == 200
            body = resp.json()
            assert body["request_id"] == "req-1"
            assert body["count"] == 1


class TestLogsBySpanApi:
    """GET /flows/api/v1/observability/logs/by-span/{span_id}"""

    @pytest.mark.asyncio
    async def test_returns_entries(self, client, app, auth_headers_system, loki_entries, di):
        with observability_di(app, di, loki_client=MockLokiClient(entries=loki_entries)):
            resp = await client.get(
                "/flows/api/v1/observability/logs/by-span/span01",
                headers=auth_headers_system,
            )
            assert resp.status_code == 200
            body = resp.json()
            assert body["span_id"] == "span01"
            assert body["count"] == 1


class TestLogsByUserApi:
    """GET /flows/api/v1/observability/logs/by-user/{user_id}"""

    @pytest.mark.asyncio
    async def test_returns_entries(self, client, app, auth_headers_system, loki_entries, di):
        with observability_di(app, di, loki_client=MockLokiClient(entries=loki_entries)):
            resp = await client.get(
                "/flows/api/v1/observability/logs/by-user/user_test",
                headers=auth_headers_system,
            )
            assert resp.status_code == 200
            body = resp.json()
            assert body["user_id"] == "user_test"
            assert body["count"] == 1
