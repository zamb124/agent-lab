"""Регистрация NETWORKLE scheduled-задач в едином TaskIQ-реестре."""

from __future__ import annotations

import inspect
from collections.abc import Callable
from typing import cast

import pytest
from httpx2 import AsyncClient

from apps.networkle.di import NetworkleDi
from apps.networkle.tasks.task_names import (
    NETWORKLE_GENERATE_NAMESPACE_SUGGESTS,
    NETWORKLE_RECONCILE_DAILY_SUMMARY,
    NETWORKLE_REFRESH_MEMORY_BANKS,
    SCHEDULED_NAMESPACE_INTEGRATION_UNIFIED_SYNC,
)
from apps.rag.tasks.task_names import RAG_REEMBED_STALE_DOCUMENTS_TICK
from apps.worker_manifest import all_queues
from apps.worker_manifest.runtime import wire_all, wire_worker
from core.authz.errors import AuthzDenied
from core.tasks import registered_queue_brokers, scheduled_task_specs
from tests.fixtures.networkle_test_setup import suggestion_schedule

pytestmark = pytest.mark.real_taskiq

# Impl-модули требуют брокер очереди до import (@platform_task).
_ = wire_worker("networkle")
_ = wire_worker("networkle_summary")

from apps.networkle.tasks.daily_summary_tasks import (  # noqa: E402
    reconcile_daily_summary_task,
)
from apps.networkle.tasks.memory_bank_tasks import (  # noqa: E402
    networkle_refresh_memory_banks,
)
from apps.networkle.tasks.scheduled_integration_sync_tasks import (  # noqa: E402
    scheduled_namespace_integration_unified_sync,
)
from apps.networkle.tasks.suggest_tasks import (  # noqa: E402
    networkle_generate_namespace_suggests_tick,
)


def _task_signature(task: object) -> inspect.Signature:
    wrapped = cast(Callable[..., object], task)
    unwrapped = cast(Callable[..., object], inspect.unwrap(wrapped))
    return inspect.signature(unwrapped)


def test_networkle_scheduler_tasks_are_registered_for_scheduler() -> None:
    wire_all()
    scheduled_by_name = {spec.name: spec for spec in scheduled_task_specs()}
    brokers = registered_queue_brokers()
    expected_queues = {
        SCHEDULED_NAMESPACE_INTEGRATION_UNIFIED_SYNC.name: "networkle",
        RAG_REEMBED_STALE_DOCUMENTS_TICK.name: "rag",
        NETWORKLE_REFRESH_MEMORY_BANKS.name: "networkle",
        NETWORKLE_GENERATE_NAMESPACE_SUGGESTS.name: "networkle",
        NETWORKLE_RECONCILE_DAILY_SUMMARY.name: "networkle_summary",
    }

    assert {name for name in scheduled_by_name if "reembed" in name} == {RAG_REEMBED_STALE_DOCUMENTS_TICK.name}
    for task_name, queue in expected_queues.items():
        assert scheduled_by_name[task_name].queue == queue
        assert brokers[queue].find_task(task_name) is not None


def test_networkle_scheduled_tasks_accept_scheduler_payload() -> None:
    bank_signature = _task_signature(networkle_refresh_memory_banks)
    assert {"schedule_task_id", "company_id"} <= set(bank_signature.parameters)
    suggest_sig = _task_signature(networkle_generate_namespace_suggests_tick)
    reconcile_sig = _task_signature(reconcile_daily_summary_task)
    integration_sig = _task_signature(scheduled_namespace_integration_unified_sync)

    assert "schedule_task_id" in suggest_sig.parameters
    assert "schedule_task_id" in reconcile_sig.parameters
    assert "company_id" in reconcile_sig.parameters
    assert "schedule_task_id" in integration_sig.parameters


def test_networkle_queue_is_in_platform_wiring() -> None:
    assert "networkle" in all_queues()
    assert "networkle_summary" in all_queues()


@pytest.mark.asyncio
async def test_suggest_tick_requires_matching_active_schedule(
    scheduler_client_http: AsyncClient, auth_headers_system: dict[str, str], networkle_worker_di: NetworkleDi,
    unique_id: str, system_user_id: str,
) -> None:
    namespace = f"g_{unique_id}"
    async with suggestion_schedule(scheduler_client_http, auth_headers_system, namespace) as schedule:
        assert schedule.created_by_user_id == system_user_id
        with pytest.raises(AuthzDenied):
            await networkle_generate_namespace_suggests_tick(
                schedule.company_id, namespace + "_other", schedule.schedule_task_id, di=networkle_worker_di,
            )
    with pytest.raises(AuthzDenied):
        await networkle_generate_namespace_suggests_tick(
            schedule.company_id, namespace, schedule.schedule_task_id, di=networkle_worker_di,
        )
