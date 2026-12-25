"""Контракт OpenFGA, Flows и Sandbox для двух независимых компаний."""

import asyncio

import pytest
from httpx2 import AsyncClient

from apps.flows.di import FlowsDi
from apps.flows.src.models.a2a_projection import A2ATaskProjection
from apps.flows.src.models.flow_config import FlowConfig
from apps.frontend.di import FrontendDi
from core.authz.models import AuthzObject
from core.identity.flow_employee import flow_employee_user_id
from core.sandbox.registry import SandboxProgram
from core.types import JsonObject, parse_json_object, require_json_object
from tests.fixtures.auth import (
    Principal,
    seed_principal,
    service_client_asgi_auth_context,
    temporary_company_context,
)
from tests.fixtures.clients import ServiceClients
from tests.fixtures.flow_graphs import response_graph
from tests.fixtures.variables_helpers import (
    SECRETS_API_PREFIX,
    static_variable_write_payload,
    upsert_static_variable_via_secrets_http,
)
from tests.flows._a2a_v1 import A2A_HEADERS, SEND_MESSAGE, a2a_rpc
from tests.flows._flow_groups import assert_flow_group_access, temporary_flow_groups
from tests.flows._flow_ui_session import (
    a2a_get_task,
    a2a_send,
    completed_task_id,
    input_required_task_id,
    state_from_task,
    status_text,
    text_message,
)
from tests.flows._flow_versions import FLOWS, publish_flow

pytestmark = [pytest.mark.asyncio, pytest.mark.no_test_doubles, pytest.mark.no_service_client_patch]


def _label_graph(flow_id: str, variables: JsonObject) -> JsonObject:
    graph = response_graph(
        flow_id,
        (
            "def run(args, state):\n"
            "    state['response'] = state['variables']['label'] + state['variables'].get('suffix', '')\n"
            "    return state\n"
        ),
    )
    graph["variables"] = variables
    return graph


async def _save_label(client: AsyncClient, actor: Principal, key: str, value: str) -> None:
    saved = await client.post(
        f"{SECRETS_API_PREFIX}/variables",
        headers=actor.headers,
        json=static_variable_write_payload(key, value),
    )
    assert saved.status_code == 200
    assert saved.json()["variable_key"] == key


async def _check_run(
    client: AsyncClient,
    actor: Principal,
    flow_id: str,
    step: int,
    *,
    expected: str,
    branch_id: str | None = None,
    version: str | None = None,
) -> str:
    task = await a2a_send(
        client,
        flow_id=flow_id,
        auth_headers=actor.headers,
        branch_id=branch_id,
        metadata={"version": version} if version is not None else None,
        message=text_message(context_id=f"{flow_id}-{step}", text="label"),
    )
    task_id = completed_task_id(task)
    stored = await a2a_get_task(
        client, flow_id=flow_id, task_id=task_id, auth_headers=actor.headers
    )
    assert completed_task_id(stored) == task_id
    assert status_text(task) == status_text(stored) == expected
    assert state_from_task(task) == state_from_task(stored)
    return task_id


@pytest.mark.sandbox_vm(slots=2)
async def test_same_program_uses_active_company_variable(
    frontend_di: FrontendDi,
    frontend_client_http: AsyncClient,
    flows_client_http: AsyncClient,
    secrets_client_http: AsyncClient,
    unique_id: str,
) -> None:
    """Одна функция в двух компаниях при чередовании и одновременной отправке задач."""
    first = await seed_principal(frontend_di, unique_id=f"a-{unique_id}")
    second = await seed_principal(frontend_di, unique_id=f"b-{unique_id}")
    reader = await seed_principal(
        frontend_di, unique_id=f"reader-{unique_id}", company_id=first.company_id, roles=["member"]
    )
    key = f"label_{unique_id}"
    flow_id = f"labels_{unique_id}"
    graph = _label_graph(flow_id, {"label": f"@var:{key}"})
    for actor in (first, second):
        await _save_label(secrets_client_http, actor, key, actor.company_id)
        _ = await publish_flow(flows_client_http, actor, {**graph, "name": actor.company_id})

    publications: list[SandboxProgram] = []
    for owner, other in ((first, second), (second, first)):
        obj = AuthzObject.flow(flow_id, company_id=owner.company_id)
        assert await frontend_di.authz_service.can_view(obj, user_id=owner.user_id)
        assert await frontend_di.authz_service.can_edit(obj, user_id=owner.user_id)
        assert not await frontend_di.authz_service.can_view(obj, user_id=other.user_id)
        assert await frontend_di.authz_service.can_view(obj, user_id=reader.user_id) == (
            owner.company_id == first.company_id
        )
        assert not await frontend_di.authz_service.can_edit(obj, user_id=reader.user_id)
        saved = await flows_client_http.get(FLOWS + flow_id, headers=owner.headers)
        assert saved.status_code == 200
        nodes = require_json_object(parse_json_object(saved.content)["nodes"])
        program_id = require_json_object(nodes["main"])["program_id"]
        assert isinstance(program_id, str)
        with temporary_company_context(owner.company_id):
            program = await SandboxProgram.get(program_id)
        assert program is not None and program.is_function
        assert program.company_id == owner.company_id
        publications.append(program)

        card = await frontend_client_http.get(
            "/frontend/api/authz/explorer/by-object",
            headers=owner.headers,
            params={"object_type": obj.object_type.value, "object_key": obj.object_key},
        )
        assert card.status_code == 200
        assert card.json()["title_status"] == "loaded"
        assert card.json()["title"] == owner.company_id

    program_a, program_b = publications
    assert program_a.source_digest == program_b.source_digest
    assert program_a.program_id != program_b.program_id

    visible = await flows_client_http.get(FLOWS + flow_id, headers=reader.headers)
    assert visible.status_code == 200
    assert visible.json()["name"] == first.company_id

    async def check_run(actor: Principal, step: int) -> str:
        return await _check_run(flows_client_http, actor, flow_id, step, expected=actor.company_id)

    sequential = [await check_run(actor, step) for step, actor in enumerate((first, second, first))]
    concurrent = await asyncio.gather(check_run(reader, 3), check_run(second, 4))
    assert len({*sequential, *concurrent}) == 5


@pytest.mark.sandbox_vm(slots=2)
async def test_personal_binding_is_scoped_to_executor_on_sandbox_runs(
    di: FlowsDi,
    frontend_di: FrontendDi,
    flows_client_http: AsyncClient,
    service_clients: ServiceClients,
    secrets_service: None,
    unique_id: str,
) -> None:
    """Одинаковая ссылка в двух компаниях. В ответе только результат сравнения."""
    _ = secrets_service
    first = await seed_principal(frontend_di, unique_id=f"binding-a-{unique_id}")
    second = await seed_principal(frontend_di, unique_id=f"binding-b-{unique_id}")
    reader = await seed_principal(
        frontend_di, unique_id=f"peer-{unique_id}", company_id=first.company_id, roles=["member"]
    )
    flow_id = f"personal_{unique_id}"
    key = f"marker_{unique_id}"
    graph = response_graph(
        flow_id,
        (
            "def run(args, state):\n"
            "    fields = state['variables']\n"
            "    marker = fields['binding']\n"
            "    if marker is None:\n"
            "        state['response'] = 'absent'\n"
            "    elif marker == 'fixture/' + fields['user_id']:\n"
            "        state['response'] = 'own'\n"
            "    else:\n"
            "        state['response'] = 'unexpected'\n"
            "    return state\n"
        ),
    )
    graph["variables"] = {"binding": f"@var:{key}"}
    for owner in (first, second):
        async with service_clients.open("secrets", owner.headers) as client:
            _ = await upsert_static_variable_via_secrets_http(
                client, key, f"fixture/{owner.user_id}", secret=True, scope="user"
            )
        _ = await publish_flow(flows_client_http, owner, graph)

    async def check(actor: Principal, step: int, expected: str) -> str:
        obj = AuthzObject.flow(flow_id, company_id=actor.company_id)
        assert await di.authz_service.can_view(obj, user_id=actor.user_id)
        return await _check_run(flows_client_http, actor, flow_id, step, expected=expected)

    initial = await asyncio.gather(check(first, 0, "own"), check(second, 0, "own"))
    peer_task = await check(reader, 1, "absent")
    async with service_clients.open("secrets", first.headers) as client:
        removed = await client.delete(f"{SECRETS_API_PREFIX}/variables/{key}")
        assert removed.status_code == 200
    after = await asyncio.gather(check(first, 2, "absent"), check(second, 2, "own"))
    continued = await asyncio.gather(check(first, 0, "absent"), check(second, 0, "own"))
    assert len({*initial, peer_task, *after, *continued}) == 7


@pytest.mark.sandbox_vm(slots=2)
async def test_paused_branch_rechecks_personal_binding_on_reply(
    di: FlowsDi,
    frontend_di: FrontendDi,
    flows_client_http: AsyncClient,
    service_clients: ServiceClients,
    secrets_service: None,
    unique_id: str,
) -> None:
    """У одного владельца метка удалена, у другого обновлена до ответа на вопрос."""
    _ = secrets_service
    first = await seed_principal(frontend_di, unique_id=f"paused-a-{unique_id}")
    second = await seed_principal(frontend_di, unique_id=f"paused-b-{unique_id}")
    flow_id = f"paused_binding_{unique_id}"
    context_id = f"pending-{unique_id}"
    key = f"private_{unique_id}"
    branch = "review"
    graph = response_graph(
        flow_id,
        (
            "def run(args, state):\n"
            "    fields = state['variables']\n"
            "    value = fields['binding']\n"
            "    caption = fields['caption']\n"
            "    if state['content'] == 'start':\n"
            "        expected = 'first-' + fields['user_id']\n"
            "        if value == expected and caption == 'item-' + expected:\n"
            "            raise FlowInterrupt(question='Подтвердить?')\n"
            "    result = 'unexpected'\n"
            "    if value is None and caption is None:\n"
            "        result = 'absent'\n"
            "    elif value == 'second' and caption == 'item-second':\n"
            "        result = 'updated'\n"
            "    state['response'] = '/'.join([fields['company_id'], fields['note'], result])\n"
            "    return state\n"
        ),
    )
    graph["variables"] = {"note": "default", "binding": "base", "caption": "base"}
    graph["branches"] = {
        branch: {
            "name": "Review",
            "variables": {"binding": f"@var:{key}", "caption": f"item-@var:{key}"},
        }
    }

    async def start(actor: Principal) -> str:
        async with service_clients.open("secrets", actor.headers) as client:
            _ = await upsert_static_variable_via_secrets_http(
                client, key, f"first-{actor.user_id}", secret=True, scope="user"
            )
        _ = await publish_flow(flows_client_http, actor, graph)
        obj = AuthzObject.flow_branch(flow_id, branch, company_id=actor.company_id)
        assert await di.authz_service.can_view(obj, user_id=actor.user_id)
        task = await a2a_send(
            flows_client_http, flow_id=flow_id, auth_headers=actor.headers, branch_id=branch,
            metadata={"variables": {"note": "kept"}},
            message=text_message(context_id=context_id, text="start"),
        )
        return input_required_task_id(task)

    async def finish(actor: Principal, task_id: str, expected: str) -> None:
        task = await a2a_send(
            flows_client_http, flow_id=flow_id, auth_headers=actor.headers, branch_id=branch,
            message=text_message(context_id=context_id, task_id=task_id, text="approve"),
        )
        assert completed_task_id(task) == task_id
        assert status_text(task) == f"{actor.company_id}/kept/{expected}"

    left, right = await asyncio.gather(start(first), start(second))
    assert left != right
    async with service_clients.open("secrets", first.headers) as client:
        deleted = await client.delete(f"{SECRETS_API_PREFIX}/variables/{key}")
        assert deleted.status_code == 200
    async with service_clients.open("secrets", second.headers) as client:
        updated = await upsert_static_variable_via_secrets_http(
            client, key, "second", secret=True, scope="user"
        )
        assert updated["version"] == 2
    _ = await asyncio.gather(finish(first, left, "absent"), finish(second, right, "updated"))


@pytest.mark.sandbox_vm
async def test_branch_variables_follow_merge_and_replace(
    frontend_di: FrontendDi,
    flows_client_http: AsyncClient,
    secrets_client_http: AsyncClient,
    unique_id: str,
) -> None:
    """Одинаковая привязка веток с разным наследованием и возврат к базовой версии."""
    owner = await seed_principal(frontend_di, unique_id=f"branches-{unique_id}")
    flow_id = f"branches_{unique_id}"
    base_key = f"base_{unique_id}"
    branch_key = f"review_{unique_id}"
    await _save_label(secrets_client_http, owner, base_key, "base")
    await _save_label(secrets_client_http, owner, branch_key, "review")
    graph = _label_graph(flow_id, {"label": f"@var:{base_key}", "suffix": "-inherited"})
    graph["branches"] = {
        mode: {"name": mode, "variables_mode": mode, "variables": {"label": f"@var:{branch_key}"}}
        for mode in ("merge", "replace")
    }
    _ = await publish_flow(flows_client_http, owner, graph)
    for branch in ("merge", "replace"):
        obj = AuthzObject.flow_branch(flow_id, branch, company_id=owner.company_id)
        assert await frontend_di.authz_service.can_view(obj, user_id=owner.user_id)

    cases = [
        (None, "base-inherited"),
        ("merge", "review-inherited"),
        ("replace", "review"),
        (None, "base-inherited"),
    ]
    for step, (branch_id, expected) in enumerate(cases):
        _ = await _check_run(
            flows_client_http, owner, flow_id, step, expected=expected, branch_id=branch_id
        )


@pytest.mark.sandbox_vm
async def test_flow_employee_keeps_initiator_and_company(
    frontend_di: FrontendDi,
    flows_client_http: AsyncClient,
    unique_id: str,
) -> None:
    """Два инициатора одного сотрудника, общая компания и отдельные задачи."""
    owner = await seed_principal(frontend_di, unique_id=f"curator-{unique_id}")
    reader = await seed_principal(
        frontend_di, unique_id=f"caller-{unique_id}", company_id=owner.company_id, roles=["member"]
    )
    flow_id = f"greeting_{unique_id}"
    graph = response_graph(
        flow_id,
        (
            "def run(args, state):\n"
            "    profile = state['variables']\n"
            "    state['response'] = '/'.join([profile['company_id'], profile['user_id'], profile['employee_id']])\n"
            "    return state\n"
        ),
    )
    graph["employee"] = {"enabled": True, "roles": ["member"], "curator_user_ids": [owner.user_id]}
    _ = await publish_flow(flows_client_http, owner, graph)
    employee_id = flow_employee_user_id(flow_id)
    company = AuthzObject.company(owner.company_id)
    authz = frontend_di.authz_service
    try:
        assert await authz.can_view(company, user_id=employee_id)
        obj = AuthzObject.flow(flow_id, company_id=owner.company_id)
        for step, actor in enumerate((owner, reader)):
            assert await authz.can_view(obj, user_id=actor.user_id)
            _ = await _check_run(
                flows_client_http,
                actor,
                flow_id,
                step,
                expected=f"{owner.company_id}/{actor.user_id}/{employee_id}",
            )
    finally:
        deleted = await flows_client_http.delete(FLOWS + flow_id, headers=owner.headers)
        _ = deleted.raise_for_status()
    assert not await authz.can_view(company, user_id=employee_id)


@pytest.mark.sandbox_vm
async def test_pinned_flow_and_rollback_keep_company_bindings(
    frontend_di: FrontendDi,
    flows_client_http: AsyncClient,
    secrets_client_http: AsyncClient,
    unique_id: str,
) -> None:
    """Версия фиксирует граф. Метку выбирает Secrets текущей компании на момент запуска."""
    first = await seed_principal(frontend_di, unique_id=f"revision-a-{unique_id}")
    second = await seed_principal(frontend_di, unique_id=f"revision-b-{unique_id}")
    flow_id = f"release_{unique_id}"
    key = f"caption_{unique_id}"
    graph = _label_graph(flow_id, {"label": f"@var:{key}", "suffix": "-v1"})
    await _save_label(secrets_client_http, first, key, "before")
    await _save_label(secrets_client_http, second, key, "beta")
    original = await publish_flow(flows_client_http, first, graph)
    independent = await publish_flow(flows_client_http, second, graph)
    updated = await publish_flow(
        flows_client_http,
        first,
        _label_graph(flow_id, {"label": f"@var:{key}", "suffix": "-v2"}),
        base_version=original,
    )
    assert updated != original
    await _save_label(secrets_client_http, first, key, "alpha")
    path = FLOWS + flow_id
    for actor, versions in ((first, [updated, original]), (second, [independent])):
        obj = AuthzObject.flow(flow_id, company_id=actor.company_id)
        assert await frontend_di.authz_service.can_edit(obj, user_id=actor.user_id)
        history = await flows_client_http.get(f"{path}/versions", headers=actor.headers)
        assert history.status_code == 200
        assert history.json()["items"] == versions

    cases = [
        (0, first, original, original, "alpha-v1"),
        (1, second, None, independent, "beta-v1"),
        (2, first, None, updated, "alpha-v2"),
        (0, first, None, original, "alpha-v1"),  # Продолжение исходной сессии.
    ]
    tasks: set[str] = set()
    for step, actor, requested, revision, expected in cases:
        task_id = await _check_run(
            flows_client_http, actor, flow_id, step, expected=expected, version=requested
        )
        assert task_id not in tasks
        tasks.add(task_id)
        record = await A2ATaskProjection.objects.filter(
            company_id=actor.company_id, task_id=task_id
        ).get()
        assert record.owner_user_id == actor.user_id
        assert record.flow_config_version == revision

    restored = await flows_client_http.post(
        f"{path}/versions/{original}/rollback", headers=first.headers
    )
    assert restored.status_code == 200
    assert restored.json()["version"] == original
    for actor, current in ((first, original), (second, independent)):
        response = await flows_client_http.get(path, headers=actor.headers)
        assert response.status_code == 200
        assert response.json()["version"] == current
    _ = await _check_run(flows_client_http, first, flow_id, 3, expected="alpha-v1")


@pytest.mark.sandbox_vm(slots=2)
async def test_paused_flow_checks_current_group_on_resume(
    di: FlowsDi,
    frontend_di: FrontendDi,
    frontend_client_http: AsyncClient,
    flows_client_http: AsyncClient,
    secrets_client_http: AsyncClient,
    unique_id: str,
) -> None:
    """Отзыв в A во время паузы не влияет на одноимённую группу и диалог B."""
    flow_id = f"approval_{unique_id}"
    context_id = f"review-{unique_id}"
    groups = [f"reviewers-{unique_id}"]
    key = f"caption_{unique_id}"
    authz = di.authz_service
    graph = response_graph(
        flow_id,
        (
            "def run(args, state):\n"
            "    if state['content'] == 'start':\n"
            "        raise FlowInterrupt(question='Подтвердить?')\n"
            "    state['response'] = state['variables']['label'] + '/' + state['content']\n"
            "    return state\n"
        ),
    )
    graph["permission"] = groups
    graph["variables"] = {"label": f"@var:{key}"}

    async def prepare(tag: str) -> tuple[Principal, Principal, str]:
        owner = await seed_principal(frontend_di, unique_id=f"approval-{tag}-{unique_id}")
        reader = await seed_principal(
            frontend_di, unique_id=f"approver-{tag}-{unique_id}",
            company_id=owner.company_id, roles=["member"],
        )
        await _save_label(secrets_client_http, owner, key, owner.company_id)
        with service_client_asgi_auth_context(owner.headers):
            config = FlowConfig.model_validate(graph)
            await di.flow_write_service.persist(config, previous=None)
        obj = AuthzObject.flow(flow_id, company_id=owner.company_id)
        assert await authz.can_edit(obj, user_id=owner.user_id)
        assert not await authz.can_view(obj, user_id=reader.user_id)
        return owner, reader, config.version

    async def check_access(owner: Principal, reader: Principal, *, visible: bool) -> None:
        obj = AuthzObject.flow(flow_id, company_id=owner.company_id)
        assert await authz.can_view(obj, user_id=reader.user_id) is visible
        assert not await authz.can_edit(obj, user_id=reader.user_id)
        await assert_flow_group_access(
            frontend_client_http, admin=owner, member=reader, obj=obj, visible=visible
        )

    async def read_task(reader: Principal, task_id: str) -> A2ATaskProjection:
        return await A2ATaskProjection.objects.filter(
            company_id=reader.company_id, task_id=task_id
        ).get()

    async def pause(reader: Principal, version: str) -> A2ATaskProjection:
        paused = await a2a_send(
            flows_client_http, flow_id=flow_id, auth_headers=reader.headers,
            message=text_message(context_id=context_id, text="start"),
        )
        task_id = input_required_task_id(paused)
        task = await read_task(reader, task_id)
        assert task.owner_user_id == reader.user_id and task.flow_config_version == version
        assert task.context_id == context_id and not task.is_terminal
        return task

    async def resume(reader: Principal, before: A2ATaskProjection, reply: JsonObject, expected: str) -> None:
        completed = await a2a_send(
            flows_client_http, flow_id=flow_id, auth_headers=reader.headers, message=reply
        )
        assert completed_task_id(completed) == before.task_id
        assert status_text(completed) == f"{reader.company_id}/{expected}"
        final = await read_task(reader, before.task_id)
        assert final.is_terminal and final.latest_sequence > before.latest_sequence
        assert final.owner_user_id == reader.user_id
        assert final.flow_config_version == before.flow_config_version

    owner_a, reader_a, version_a = await prepare("a")
    owner_b, reader_b, version_b = await prepare("b")
    async with temporary_flow_groups(authz, reader_b, groups):
        await check_access(owner_a, reader_a, visible=False)
        async with temporary_flow_groups(authz, reader_a, groups):
            await check_access(owner_a, reader_a, visible=True)
            first, second = await asyncio.gather(pause(reader_a, version_a), pause(reader_b, version_b))
            assert first.task_id != second.task_id
            assert first.session_id == second.session_id

        await check_access(owner_a, reader_a, visible=False)
        await check_access(owner_b, reader_b, visible=True)
        reply_a = text_message(context_id=context_id, text="approved", task_id=first.task_id)
        reply_b = text_message(context_id=context_id, text="declined", task_id=second.task_id)
        denied = await flows_client_http.post(
            f"/flows/api/v1/{flow_id}",
            headers={**reader_a.headers, **A2A_HEADERS},
            json=a2a_rpc(SEND_MESSAGE, {"message": reply_a}),
        )
        assert denied.status_code == 403
        await resume(reader_b, second, reply_b, "declined")
        after = await read_task(reader_a, first.task_id)
        assert after.latest_sequence == first.latest_sequence
        assert after.task_state == first.task_state
        assert after.task_json == first.task_json

    async with temporary_flow_groups(authz, reader_a, groups):
        await check_access(owner_b, reader_b, visible=False)
        await check_access(owner_a, reader_a, visible=True)
        await resume(reader_a, first, reply_a, "approved")
    await check_access(owner_a, reader_a, visible=False)
