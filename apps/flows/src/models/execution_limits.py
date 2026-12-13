"""
Wall-clock потолки для run flow и нод: значения из FlowSettings (conf.json, services.flows).
"""

from __future__ import annotations

from apps.flows.config import get_settings
from core.capabilities.models import (
    CODE_EXEC_HTTP_TIMEOUT_SLACK_SECONDS,
    CODE_SANDBOX_DEFAULT_WALL_TIME_LIMIT_SECONDS,
)


def get_graph_max_iterations() -> int:
    return get_settings().graph_max_iterations


def get_flow_execution_wall_time_cap_seconds() -> int:
    return get_settings().flow_execution_wall_time_cap_seconds


def get_node_execution_wall_time_cap_seconds() -> int:
    return get_settings().node_execution_wall_time_cap_seconds


CODE_VALIDATE_HTTP_TIMEOUT_SECONDS = 15.0


def get_remote_validate_http_timeout_seconds() -> float:
    """HTTP timeout валидации: AST/compile — миллисекунды, 15s — уже зависший workload.

    Клиентский запас над фасадным `_VALIDATE_TIMEOUT_SECONDS` (10s) sandbox.
    """
    return CODE_VALIDATE_HTTP_TIMEOUT_SECONDS


def get_remote_exec_http_timeout_seconds() -> float:
    wall_time_limit_seconds = min(
        CODE_SANDBOX_DEFAULT_WALL_TIME_LIMIT_SECONDS,
        get_node_execution_wall_time_cap_seconds(),
    )
    return float(wall_time_limit_seconds) + CODE_EXEC_HTTP_TIMEOUT_SLACK_SECONDS
