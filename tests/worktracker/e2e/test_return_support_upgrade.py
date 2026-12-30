"""Переход со штатной поставки до выбора задачи. Реальные версии, A2A, очередь и оператор."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
from httpx2 import AsyncClient

from apps.flows.di import FlowsDi
from apps.flows.src.models.flow_config import FlowConfig
from apps.flows.src.services.bundle_upgrade import require_safe_bundle_update
from apps.flows.src.services.flows_loader import FlowsLoader
from core.a2a.methods import GET_TASK
from core.clients.flow_ui_client import FlowUIClient, task_ui_events
from core.errors.boundary import PlatformConflictError
from core.types import JsonArray, parse_json_object, require_json_array, require_json_object
from core.ui_document.protocol import FlowUIActionMessage, FlowUINavigate
from core.worktracker.models import UserActor, UsersAssignment, WorkItem, WorkQueue
from core.worktracker.service import WorkItemService
from tests.flows._a2a_v1 import a2a_headers, a2a_rpc
from tests.realtime.centrifugo_ws import connect_centrifugo, rpc_platform_event, wait_platform_event
from tests.worktracker.conftest import API_PREFIX
from tests.worktracker.helpers.return_support import click, open_support, request_review

pytestmark = [pytest.mark.asyncio, pytest.mark.e2e, pytest.mark.real_taskiq, pytest.mark.timeout(300)]
BUNDLE = "return_support"
# Неизменённый вход для миграции из 95edd5f6096e, blob f04023e041f5e356f9e85323f609e60f091571ef.
ARCHIVE = Path(__file__).resolve().parents[1] / "fixtures/95edd5f6096e"
FLOWS = Path(__file__).resolve().parents[3] / "apps/flows"


@pytest.fixture
def archived_loader(di: FlowsDi) -> FlowsLoader:
    return FlowsLoader(
        bundles_dir=ARCHIVE, registry_path=FLOWS / "registry.yaml",
        flow_access_service=di.flow_access_service, files_service=di.files_service,
    )


async def test_registry_revision_requires_unmodified_source_and_content(archived_loader: FlowsLoader) -> None:
    loader = FlowsLoader(bundles_dir=FLOWS / "bundles", registry_path=FLOWS / "registry.yaml")
    previous = await archived_loader.build_flow_bundle_config(BUNDLE)
    candidate = await loader.build_flow_bundle_config(BUNDLE)
    assert previous and candidate and previous.source == candidate.source == "file"
    assert previous.flow_id == candidate.flow_id == BUNDLE
    assert previous.content_signature() != candidate.content_signature()
    require_safe_bundle_update(BUNDLE, previous, candidate)
    customized = previous.model_copy(deep=True)
    assert customized.interface is not None
    customized.interface.conversation_settings().show_model = False
    for changed in (
        customized,
        previous.model_copy(update={"source": "api"}),
        previous.model_copy(update={"permission": ["restricted"]}),
        previous.model_copy(update={"hidden": not previous.hidden}),
        previous.model_copy(update={"metadata": {"note": "local"}}),
    ):
        with pytest.raises(PlatformConflictError) as conflict:
            require_safe_bundle_update(BUNDLE, changed, candidate)
        assert conflict.value.error_code == "flow_bundle_modified"
    with pytest.raises(PlatformConflictError):
        require_safe_bundle_update(BUNDLE, previous, candidate.model_copy(update={"name": "unknown"}))


@pytest_asyncio.fixture
async def previous_support(
    archived_loader: FlowsLoader, unique_id: str, flows_client_http: AsyncClient,
    auth_headers_system: dict[str, str],
) -> AsyncIterator[FlowConfig]:
    target = await archived_loader.reload_flow_bundle(BUNDLE, target_flow_id=f"upgrade_{unique_id}")
    try:
        previous = await FlowConfig.current_for_flow(target)
        assert previous and previous.source == "api"
        assert await FlowConfig.list_version_strings_by_version_desc(target) == [previous.version]
        yield previous
    finally:
        removed = await flows_client_http.delete(f"/flows/api/v1/flows/{target}", headers=auth_headers_system)
        assert removed.status_code == 200, removed.text


@pytest_asyncio.fixture
async def returns_queue(worktracker_service: WorkItemService, system_user_id: str) -> AsyncIterator[WorkQueue]:
    queue = await worktracker_service.create_queue(
        company_id="system", name="Возвраты", slug="returns", creator=UserActor(user_id=system_user_id),
    )
    try:
        yield queue
    finally:
        await worktracker_service.delete_queue(
            company_id="system", work_queue_id=queue.work_queue_id, actor_user_id=system_user_id,
        )


async def upgrade(http: AsyncClient, headers: dict[str, str], previous: FlowConfig) -> FlowConfig:
    response = await http.post(
        f"/flows/api/v1/flows/{previous.flow_id}/reload-from-bundle",
        headers=headers, json={"bundle_id": BUNDLE},
    )
    assert response.status_code == 200, response.text
    current = await FlowConfig.current_for_flow(previous.flow_id)
    assert current and current.source == previous.source and current.version != previous.version
    assert await FlowConfig.list_version_strings_by_version_desc(previous.flow_id) == [
        current.version, previous.version,
    ]
    return current


@pytest.mark.usefixtures("realtime_service")
async def test_local_changes_survive_reload(
    previous_support: FlowConfig, flows_client_http: AsyncClient, auth_headers_system: dict[str, str],
    auth_token_system: str,
) -> None:
    local = previous_support.model_copy(deep=True)
    local.name = "Название владельца"
    local.metadata = {"sticky_notes": [{"text": "Личная заметка"}]}
    assert local.nodes
    local.nodes["senior"]["work_queue_slug"] = "custom"
    assert await FlowConfig.create_version(local, base_version=previous_support.version)
    response = await flows_client_http.post(
        f"/flows/api/v1/flows/{local.flow_id}/reload-from-bundle",
        headers=auth_headers_system, json={"bundle_id": BUNDLE},
    )
    assert response.status_code == 409, response.text
    error = parse_json_object(response.content)
    assert error["error_code"] == "flow_bundle_modified"
    params = require_json_object(error["error_params"])
    assert params["sections"] == "interface, metadata, name, nodes"
    assert params["current_version"] == local.version
    assert params["change_groups"] == "identity,interface,logic,notes"
    assert local.name not in response.text and "Личная заметка" not in response.text
    async with connect_centrifugo(auth_token_system) as ws:
        accepted = await rpc_platform_event(
            ws, event_type="flows/flows/reload_from_bundle_requested", company_id="system",
            payload={"flow_id": local.flow_id, "bundle_id": BUNDLE},
        )
        assert accepted["accepted"] is True
        failed = await wait_platform_event(
            ws, type_="flows/flows/reload_from_bundle_failed",
            meta_where={"causation_id": accepted["event_id"]}, timeout=30,
        )
        details = require_json_object(failed["payload"])
        assert details["error_code"] == error["error_code"]
        assert details["error_params"] == params
    saved = await FlowConfig.current_for_flow(local.flow_id)
    assert saved and saved.version == local.version and saved.content_signature() == local.content_signature()
    assert await FlowConfig.list_version_strings_by_version_desc(local.flow_id) == [
        local.version, previous_support.version,
    ]


type PreviousReview = tuple[FlowConfig, WorkItem, FlowUIClient, FlowUIActionMessage]


async def confirmation_history(http: AsyncClient, client: FlowUIClient) -> JsonArray:
    task_id = client.tasks[0]["id"]
    response = await http.post(
        f"/flows/api/v1/{client.flow_id}", headers=a2a_headers(client.headers),
        json=a2a_rpc(GET_TASK, {"id": task_id, "historyLength": 100}),
    )
    assert response.status_code == 200, response.text
    task = require_json_object(parse_json_object(response.content)["result"])
    assert task["id"] == task_id and task["contextId"] == client.context_id
    return require_json_array(task["history"])


@pytest_asyncio.fixture
async def previous_review(
    previous_support: FlowConfig, auth_headers_system: dict[str, str],
    worktracker_service: WorkItemService, system_user_id: str, unique_id: str,
) -> PreviousReview:
    previous = previous_support
    item = await worktracker_service.create_manual_task(
        company_id="system", title=unique_id, created_by=UserActor(user_id=system_user_id),
        assignment=UsersAssignment(user_ids=[system_user_id]),
    )
    client = await open_support(previous.flow_id, auth_headers_system, unique_id)
    first = await client.send(f"/worktracker/tasks/{item.work_item_id}\n5000")
    return previous, item, client, click(first.task, "dispute")


@pytest.mark.usefixtures("sandbox_services", "taskiq_worker")
async def test_upgrade_rejects_old_confirmation(
    previous_review: PreviousReview,
    flows_client_http: AsyncClient, auth_headers_system: dict[str, str], di: FlowsDi,
    returns_queue: WorkQueue,
) -> None:
    previous, item, client, stale = previous_review
    history = await confirmation_history(flows_client_http, client)
    assert history and item.work_item_id in str(history)
    current = await upgrade(flows_client_http, auth_headers_system, previous)
    repeated = await upgrade(flows_client_http, auth_headers_system, previous)
    assert repeated.version == current.version
    result = await client.send(action=stale)
    assert result.status == "completed" and "устарело" in result.response
    assert FlowUINavigate(page_id="choose") in task_ui_events(result.task)
    state = await di.workflow_runtime.get_state(f"{previous.flow_id}:{client.context_id}")
    assert state and state.flow_config_version == current.version and not state.interrupt
    assert not state.ui_slots
    assert await confirmation_history(flows_client_http, client) == history
    assert await WorkItem.count_for_filters(company_id="system", work_queue_id=returns_queue.work_queue_id) == 0
    selected = await client.send(action=request_review(item.work_item_id))
    assert selected.status == "completed" and item.title in str(task_ui_events(selected.task))


@pytest.mark.usefixtures("sandbox_services", "taskiq_worker")
async def test_upgrade_preserves_operator_reply(
    previous_review: PreviousReview,
    flows_client_http: AsyncClient, auth_headers_system: dict[str, str], di: FlowsDi,
    returns_queue: WorkQueue, worktracker_client_http: AsyncClient, unique_id: str,
) -> None:
    previous, _, client, stale = previous_review
    waiting = await client.send(action=stale)
    assert waiting.status == "input-required", waiting.response
    session = f"{previous.flow_id}:{client.context_id}"
    before = await di.workflow_runtime.get_state(session)
    assert before and before.interrupt and before.flow_config_version == previous.version
    ref = str(before.interrupt.correlation_id)
    handoff = await WorkItem.any_by_correlation_id("system", ref)
    assert handoff is not None
    link = handoff.flow_session_link()
    assert link and link.session_id == session and link.a2a_task_id == waiting.task["id"]
    current = await upgrade(flows_client_http, auth_headers_system, previous)
    parked = await di.workflow_runtime.get_state(session)
    assert parked and parked.interrupt == before.interrupt and parked.messages == before.messages
    assert parked.flow_config_version == previous.version
    active = await WorkItem.any_by_correlation_id("system", ref)
    assert active == handoff
    url = f"{API_PREFIX}/work-items/{handoff.work_item_id}"
    claimed = await worktracker_client_http.post(url + "/claim", headers=auth_headers_system, json={})
    assert claimed.status_code == 200, claimed.text
    answer = f"Проверено {unique_id}"
    done = await worktracker_client_http.post(
        url + "/complete", headers=auth_headers_system, json={"resolution_text": answer},
    )
    assert done.status_code == 200, done.text
    async with asyncio.timeout(90):
        while True:
            resumed = await di.workflow_runtime.get_state(session)
            if resumed and resumed.interrupt is None and resumed.response == answer:
                break
            await asyncio.sleep(0.2)
    assert resumed.flow_config_version == previous.version
    reopened = await open_support(previous.flow_id, auth_headers_system, unique_id)
    next_turn = await reopened.send("Узнать статус")
    assert next_turn.status == "completed" and "Выберите задачу" in next_turn.response
    final = await di.workflow_runtime.get_state(session)
    assert final and final.flow_config_version == current.version and not final.interrupt
    assert sum(answer in str(message) for message in final.messages) == 1
    assert await WorkItem.count_for_filters(company_id="system", work_queue_id=returns_queue.work_queue_id) == 1
