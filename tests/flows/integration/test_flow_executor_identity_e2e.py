"""Доступ к переменным по фактическому исполнителю Flow через OpenFGA и Secrets."""

import pytest
from httpx2 import AsyncClient

from apps.flows.di import FlowsDi
from apps.flows.src.mapping import MappingResolver
from apps.flows.src.models.flow_api import FlowResponse
from apps.flows.src.models.flow_config import FlowConfig, FlowEmployeeConfig
from apps.flows.src.models.mcp import MCPServerConfig
from apps.flows.src.services.execution_identity import (
    ResolvedExecutionIdentity,
    resolve_execution_context,
    resolve_handback_identity,
)
from apps.flows.src.services.mcp_client import MCPClient
from apps.flows.src.state.interrupt_manager import InterruptManager
from apps.frontend.di import FrontendDi
from core.authz.models import AuthzObject
from core.context import reset_context, set_context
from core.context.job_context import build_job_context
from core.identity.flow_employee import deactivate_flow_employee, ensure_flow_employee
from core.models.identity_models import Company, User
from core.types import JsonObject
from core.variables.resolver import VariableResolutionError, VarResolver
from tests.fixtures.auth import (
    Principal,
    seed_principal,
    service_client_asgi_auth_context,
    temporary_company_context,
)
from tests.fixtures.clients import ServiceClients
from tests.fixtures.flow_graphs import dialog_graph
from tests.fixtures.mcp_modes_stub import MCPStubFactory
from tests.fixtures.variables_helpers import (
    SECRETS_API_PREFIX,
    upsert_static_variable_via_secrets_http,
)
from tests.flows._flow_versions import FLOWS, publish_flow
from tests.flows.durable_runtime_harness import start_child_handoff
from tests.flows.fixtures.state import workflow_state

pytestmark = [pytest.mark.asyncio, pytest.mark.no_test_doubles, pytest.mark.no_service_client_patch]


async def test_flow_executor_identity_resolves_secrets_as_employee(
    di: FlowsDi,
    frontend_di: FrontendDi,
    service_clients: ServiceClients,
    secrets_service: None,
    unique_id: str,
) -> None:
    """Два человека и сотрудник используют общий ключ, личные значения остаются у создателей."""
    _ = secrets_service
    owner = await seed_principal(frontend_di, unique_id=f"owner-{unique_id}")
    admin = await seed_principal(
        frontend_di, unique_id=f"admin-{unique_id}", company_id=owner.company_id, roles=["admin"]
    )
    shared = f"shared_{unique_id}"
    personal = f"personal_{unique_id}"
    colleague = f"colleague_{unique_id}"
    flow_id = f"executor_{unique_id}"
    with temporary_company_context(owner.company_id):
        flow = FlowConfig.model_validate(dialog_graph(flow_id=flow_id, name=flow_id))
    assert flow.company_id == owner.company_id
    employee_config = FlowEmployeeConfig(
        enabled=True, roles=["member"], curator_user_ids=[owner.user_id]
    )
    delegated = flow.model_copy(update={"employee": employee_config})
    for actor, key in ((owner, personal), (admin, colleague)):
        async with service_clients.open("secrets", actor.headers) as client:
            _ = await upsert_static_variable_via_secrets_http(
                client, key, actor.user_id, secret=True, scope="user"
            )
            if actor == owner:
                _ = await upsert_static_variable_via_secrets_http(
                    client, shared, unique_id, secret=True, scope="agent"
                )

    employee = await ensure_flow_employee(
        di.authz_service,
        flow_id=flow_id,
        company_id=owner.company_id,
        name=flow_id,
        roles=employee_config.roles,
        curator_user_ids=employee_config.curator_user_ids,
    )
    company = await Company.get(owner.company_id)
    assert company is not None
    resource = AuthzObject.company(owner.company_id)

    async def check_values(
        identity: ResolvedExecutionIdentity, actor: Principal, expected_id: str
    ) -> None:
        assert identity.initiator_user_id == actor.user_id
        assert identity.context.user.user_id == expected_id
        assert await di.authz_service.can_view(resource, user_id=expected_id)
        token = set_context(identity.context)
        try:
            values = await di.variables_service.get_company_variables_map()
        finally:
            reset_context(token)
        assert values[shared] == unique_id
        assert values.get(personal) == (owner.user_id if expected_id == owner.user_id else None)
        assert values.get(colleague) == (admin.user_id if expected_id == admin.user_id else None)

    async def check_executor(
        actor: Principal, config: FlowConfig, expected_id: str
    ) -> ResolvedExecutionIdentity:
        user = await User.get(actor.user_id)
        assert user is not None
        initiator = build_job_context(
            company=company,
            user=user,
            host="test",
            trace_id=f"trace-{unique_id}",
            session_id=f"{flow_id}:{actor.user_id}",
            channel="test",
        )
        identity = await resolve_execution_context(flow_config=config, initiator_context=initiator)
        await check_values(identity, actor, expected_id)
        return identity

    try:
        parent = await check_executor(owner, flow, owner.user_id)
        _ = await check_executor(admin, flow, admin.user_id)
        child = await check_executor(owner, delegated, employee.user_id)
        _ = await check_executor(admin, delegated, employee.user_id)

        parent_session = f"{flow_id}:parent"
        resumed = await resolve_handback_identity(
            flow_config=flow,
            child_context=child.context,
            initiator_user_id=owner.user_id,
            executor_user_id=owner.user_id,
            session_id=parent_session,
        )
        assert resumed.context.session_id == parent_session
        await check_values(resumed, owner, owner.user_id)
        delegated_parent = await resolve_handback_identity(
            flow_config=delegated,
            child_context=parent.context,
            initiator_user_id=owner.user_id,
            executor_user_id=employee.user_id,
            session_id=parent_session,
        )
        await check_values(delegated_parent, owner, employee.user_id)
        with pytest.raises(ValueError, match="executor changed"):
            _ = await resolve_handback_identity(
                flow_config=flow,
                child_context=parent.context,
                initiator_user_id=owner.user_id,
                executor_user_id=employee.user_id,
                session_id=parent_session,
            )
    finally:
        await deactivate_flow_employee(
            di.authz_service, flow_id=flow_id, company_id=owner.company_id
        )

    assert not await di.authz_service.can_view(resource, user_id=employee.user_id)
    with pytest.raises(ValueError, match="not a member"):
        _ = await check_executor(owner, delegated, employee.user_id)
    _ = await check_executor(owner, flow, owner.user_id)


async def test_personal_binding_follows_executor_version_and_deletion(
    di: FlowsDi,
    frontend_di: FrontendDi,
    flows_client_http: AsyncClient,
    service_clients: ServiceClients,
    secrets_service: None,
    mcp_modes_stub: MCPStubFactory,
    unique_id: str,
) -> None:
    """Чтение графа, смена версии и удаление личного значения в двух компаниях."""
    _ = secrets_service
    owner = await seed_principal(frontend_di, unique_id=f"first-{unique_id}")
    other = await seed_principal(frontend_di, unique_id=f"second-{unique_id}")
    reader = await seed_principal(
        frontend_di, unique_id=f"reader-{unique_id}", company_id=owner.company_id, roles=["member"]
    )
    flow_id = f"binding_{unique_id}"
    key = f"personal_{unique_id}"
    ref = f"@var:{key}"
    revisions: dict[str, str] = {}
    url, upstream = mcp_modes_stub()
    server = MCPServerConfig(
        server_id=f"binding_{unique_id}",
        name="Required binding",
        url=url,
        headers={"X-Fixture": "item-@var:direct"},
    )

    def references(actor: Principal) -> JsonObject:
        return {"direct": ref, "combined": f"prefix-{ref}", "label": actor.company_id}

    def graph_for(actor: Principal, name: str) -> JsonObject:
        return {**dialog_graph(flow_id=flow_id, name=name), "variables": references(actor)}

    async def check_binding(actor: Principal, expected: str | None) -> None:
        obj = AuthzObject.flow(flow_id, company_id=actor.company_id)
        assert await di.authz_service.can_view(obj, user_id=actor.user_id)
        with service_client_asgi_auth_context(actor.headers):
            bindings = await di.flow_factory.get_resolved_variables_map(flow_id)
            pinned = await di.flow_factory.get_resolved_variables_map(
                flow_id, config_version=revisions[actor.company_id]
            )
        assert pinned == bindings
        assert bindings == {
            "direct": expected,
            "combined": f"prefix-{expected}" if expected is not None else None,
            "label": actor.company_id,
        }
        # На входе Code Agent доступны только явные привязки этой задачи.
        platform = {"LABEL": "service-only", "UNUSED": "unused"}
        projected = MappingResolver.resolve_env_mapping(
            {"LABEL": "@var:label"}, {"variables": bindings}, platform=platform
        )
        assert projected == {"LABEL": actor.company_id}
        mcp = MCPClient(server, bindings)
        before = len(upstream.recorded_requests)
        if expected is None:
            with pytest.raises(ValueError, match="template resolved to None"):
                _ = MappingResolver.resolve_env_mapping(
                    {"LABEL": "@var:direct"}, {"variables": bindings}, platform=platform
                )
            with pytest.raises(VariableResolutionError, match="resolves to null"):
                _ = await mcp.call_tool("stub_resolve_library", {})
            assert len(upstream.recorded_requests) == before
        else:
            result = await mcp.call_tool("stub_resolve_library", {})
            assert not result.is_error
            requests = upstream.recorded_requests[before:]
            assert sum(item.jsonrpc_method == "tools/call" for item in requests) == 1
            assert all(item.headers.get("X-Fixture") == f"item-{expected}" for item in requests)

    for creator, value in ((owner, "first-v1"), (other, "second-v1")):
        async with service_clients.open("secrets", creator.headers) as client:
            _ = await upsert_static_variable_via_secrets_http(
                client, key, value, secret=True, scope="user"
            )
        revisions[creator.company_id] = await publish_flow(
            flows_client_http, creator, graph_for(creator, flow_id)
        )
        await check_binding(creator, value)

    # Новое имя меняет версию графа, привязки к переменным остаются прежними.
    original = revisions[owner.company_id]
    current = await publish_flow(
        flows_client_http,
        owner,
        graph_for(owner, "Renamed"),
        base_version=original,
    )
    assert current != original

    await check_binding(reader, None)
    async with service_clients.open("secrets", owner.headers) as client:
        updated = await upsert_static_variable_via_secrets_http(
            client, key, "first-v2", secret=True, scope="user"
        )
        assert updated["version"] == 2
        await check_binding(owner, "first-v2")
        await check_binding(reader, None)
        for version in (original, current):
            preview = await flows_client_http.get(
                f"{FLOWS}{flow_id}/versions/{version}", headers=reader.headers
            )
            assert preview.status_code == 200
            card = FlowResponse.model_validate_json(preview.content)
            assert card.version == version
            assert {
                name: variable.value for name, variable in card.variables.items()
            } == references(owner)
        deleted = await client.delete(f"{SECRETS_API_PREFIX}/variables/{key}")
        assert deleted.status_code == 200

    await check_binding(owner, None)
    await check_binding(other, "second-v1")
    with service_client_asgi_auth_context(owner.headers):
        variables = await di.variables_service.get_company_variables_map()
    with pytest.raises(VariableResolutionError, match="not found"):
        _ = VarResolver.resolve_ref(ref, variables)


async def test_handoff_keeps_personal_bindings_local_to_each_flow(
    di: FlowsDi,
    frontend_di: FrontendDi,
    flows_client_http: AsyncClient,
    service_clients: ServiceClients,
    secrets_service: None,
    unique_id: str,
) -> None:
    """Два графа каждой компании обмениваются только номером заявки и решением."""
    _ = secrets_service
    first = await seed_principal(frontend_di, unique_id=f"handoff-a-{unique_id}")
    second = await seed_principal(frontend_di, unique_id=f"handoff-b-{unique_id}")
    parent_id = f"intake_{unique_id}"
    child_id = f"review_{unique_id}"
    handback = di.tool_registry.get("handback_to_parent")
    assert handback is not None
    for actor, other in ((first, second), (second, first)):
        async with service_clients.open("secrets", actor.headers) as client:
            for flow_id in (parent_id, child_id):
                _ = await upsert_static_variable_via_secrets_http(
                    client,
                    flow_id,
                    f"personal-{actor.user_id}-{flow_id}",
                    secret=True,
                    scope="user",
                )
                graph = dialog_graph(flow_id=flow_id, name=f"{actor.company_id}/{flow_id}")
                graph["variables"] = {"personal": f"@var:{flow_id}"}
                _ = await publish_flow(flows_client_http, actor, graph)
                obj = AuthzObject.flow(flow_id, company_id=actor.company_id)
                assert await di.authz_service.can_view(obj, user_id=actor.user_id)
                assert not await di.authz_service.can_view(obj, user_id=other.user_id)

        with service_client_asgi_auth_context(actor.headers):
            parent = workflow_state(
                flow_id=parent_id,
                unique_id=actor.user_id,
                content="Проверить заявку",
                user_id=actor.user_id,
                initiator_user_id=actor.user_id,
                variables=await di.flow_factory.get_resolved_variables_map(parent_id),
            )
            assert parent.variables == {"personal": f"personal-{actor.user_id}-{parent_id}"}
            request, child = await start_child_handoff(
                di, parent, child_id, case_id=actor.company_id
            )
            assert request.target_name == f"{actor.company_id}/{child_id}"
            assert child.user_id == child.initiator_user_id == actor.user_id
            child.variables.update(await di.flow_factory.get_resolved_variables_map(child_id))
            assert child.variables["personal"] == f"personal-{actor.user_id}-{child_id}"
            _ = await handback.run(
                {"response": "Готово", "variables": {"decision": "approved"}}, child
            )
            assert child.handback_return_variables == {"decision": "approved"}
            assert child.response == "Готово"
            InterruptManager.prepare_handback_resume(
                parent, child.response, child.handback_return_variables
            )
            assert parent.variables == {
                "personal": f"personal-{actor.user_id}-{parent_id}",
                "decision": "approved",
            }
