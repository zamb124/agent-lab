from __future__ import annotations

from contextlib import contextmanager
from dataclasses import replace

from core.clients.loki_client import LokiLogEntry
from core.clients.tempo_client import TempoClientError
from core.di import reset_app_di, set_app_di

SAMPLE_LOG_ENTRIES = [
    LokiLogEntry(
        timestamp="2023-11-14T12:00:00+00:00",
        level="info",
        message="flow started",
        logger="apps.flows.src.runtime",
        service="flows",
        trace_id="abc123",
        span_id="span01",
        request_id="req-1",
        user_id="user_test",
        session_id="my_flow:ctx1",
        session_agent="my_flow:ctx1",
        raw={"message": "flow started"},
    )
]


class MockLokiClient:
    def __init__(self, entries=None, raise_error=False, *, configured: bool = True):
        self._entries = entries or []
        self._raise_error = raise_error
        self.is_configured = configured

    async def query_by_trace_id(self, trace_id, time_from=None, time_to=None, limit=200):
        if self._raise_error:
            from core.clients.loki_client import LokiClientError
            raise LokiClientError("Loki недоступен")
        return self._entries

    async def query_by_session_id(self, session_id, time_from=None, time_to=None, limit=200):
        if self._raise_error:
            from core.clients.loki_client import LokiClientError
            raise LokiClientError("Loki недоступен")
        return self._entries

    async def query_by_request_id(self, request_id, time_from=None, time_to=None, limit=200):
        if self._raise_error:
            from core.clients.loki_client import LokiClientError
            raise LokiClientError("Loki недоступен")
        return self._entries

    async def query_by_span_id(self, span_id, time_from=None, time_to=None, limit=200):
        if self._raise_error:
            from core.clients.loki_client import LokiClientError
            raise LokiClientError("Loki недоступен")
        return self._entries

    async def query_by_user_id(self, user_id, time_from=None, time_to=None, limit=200):
        if self._raise_error:
            from core.clients.loki_client import LokiClientError
            raise LokiClientError("Loki недоступен")
        return self._entries


SAMPLE_SPANS = [
    {
        "span_id": "aaaa0001",
        "trace_id": "trace001",
        "parent_span_id": None,
        "operation_name": "flow.run",
        "kind": 1,
        "start_time": "2023-11-14T12:00:00+00:00",
        "end_time": "2023-11-14T12:00:01+00:00",
        "duration_ms": 1000,
        "status": "OK",
        "status_message": "",
        "service_name": "flows",
        "flow_id": "my_flow",
        "task_id": None,
        "context_id": "ctx1",
        "branch_id": None,
        "node_id": None,
        "agent_name": None,
        "session_agent": "my_flow:ctx1",
        "company_id": None,
        "attributes": {},
        "events": [],
    }
]


class MockTempoClient:
    def __init__(self, spans=None, search_ids=None, raise_error=False):
        self._spans = spans or []
        self._search_ids = search_ids or []
        self._raise_error = raise_error

    async def get_trace(self, trace_id):
        if self._raise_error:
            raise TempoClientError("Tempo недоступен")
        return self._spans

    async def search_trace_ids_by_attribute(self, attr_name, attr_value, limit=20):
        if self._raise_error:
            raise TempoClientError("Tempo недоступен")
        return self._search_ids

@contextmanager
def observability_di(app, di, **clients):
    """REST и команды используют одну копию DI до выхода из сценария."""
    active = replace(di, **clients)
    previous = set_app_di(app, active)
    try:
        yield active
    finally:
        reset_app_di(app, previous)
