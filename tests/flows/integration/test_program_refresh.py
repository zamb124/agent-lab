"""Rebuild saved functions against the current SDK without executing or rewriting them."""

import asyncio
from collections.abc import AsyncIterator

import pytest
from httpx2 import AsyncClient

from apps.flows.di import FlowsDi
from apps.flows.src.models.assistant_publication import AssistantPublication
from apps.flows.src.models.flow_api import FlowProgramRefresh
from apps.flows.src.models.flow_config import CodeEdgeCondition, FlowConfig
from core.capabilities import CAPABILITY_LANGUAGES
from tests.fixtures.auth import Principal
from tests.flows._flow_versions import save_accessible_flow
from tests.sandbox.debug_samples import EXCEPTION_SOURCES

pytestmark = [pytest.mark.usefixtures("flows_service", "sandbox_services"), pytest.mark.timeout(240)]

_OLD = "0" * 64


def _url(flow: FlowConfig) -> str:
    return f"/flows/api/v1/flows/{flow.flow_id}/versions/{flow.version}/refresh-programs"


@pytest.fixture
def patch() -> str:
    return "def run(args, state): return 42"


@pytest.fixture
async def base(di: FlowsDi, auth_token_system: str, unique_id: str, patch: str) -> AsyncIterator[FlowConfig]:
    nodes = {
        language: {
            "node_type": "code", "language": language, "entrypoint": "run",
            "code": EXCEPTION_SOURCES[language][0], "program_id": _OLD,
        }
        for language in CAPABILITY_LANGUAGES
    }
    flow = FlowConfig.model_validate({
        "flow_id": f"refresh_{unique_id}", "name": "Refresh saved programs", "entry": "python",
        "nodes": {
            **nodes,
            "batch": {
                **nodes["python"], "node_type": "map", "input_mapping": {"items": "@state:items"},
                "side_effect_policy": "idempotent",
            },
        },
        "edges": [{
            "from_node": "python", "to_node": "batch",
            "condition": {"type": "code", "language": "python", "code": "def run(args, state): return True",
                          "entrypoint": "run", "program_id": _OLD},
        }],
        "branches": {
            "variant": {"name": "Variant", "nodes_mode": "merge", "nodes": {"python": {"code": patch}}},
        },
    })
    async with Principal(auth_token_system).context():
        await save_accessible_flow(di, flow)
        yield flow


async def test_refresh_is_atomic_idempotent_and_preserves_history(
    flows_client: AsyncClient, auth_headers_system: dict[str, str], base: FlowConfig,
) -> None:
    before = base.content_signature()
    responses = await asyncio.gather(*(
        flows_client.post(_url(base), headers=auth_headers_system, timeout=180) for _ in range(2)
    ))
    assert sorted(r.status_code for r in responses) == [200, 409], [r.text for r in responses]
    result = FlowProgramRefresh.model_validate_json(next(r.content for r in responses if r.status_code == 200))
    assert result.flow_id == base.flow_id and result.previous_version == base.version != result.version
    assert result.checked == result.changed == len(CAPABILITY_LANGUAGES) + 3
    saved = await FlowConfig.current_for_flow(base.flow_id)
    assert saved is not None and saved.version == result.version
    prior = await FlowConfig.by_flow_id_and_version(base.flow_id, base.version)
    assert prior is not None and not prior.is_current and prior.content_signature() == before
    assert saved.nodes and base.nodes
    for name, node in saved.nodes.items():
        program_id = node["program_id"]
        assert isinstance(program_id, str) and len(program_id) == 64 and program_id != _OLD
        assert node["code"] == base.nodes[name]["code"]
    assert saved.nodes["python"]["program_id"] == saved.nodes["batch"]["program_id"]
    condition = saved.edges[0].condition
    assert isinstance(condition, CodeEdgeCondition) and condition.program_id not in (None, _OLD)
    patch = saved.branches["variant"].nodes
    assert patch and patch["python"]["program_id"] not in (None, _OLD, saved.nodes["python"]["program_id"])
    repeated = await flows_client.post(_url(saved), headers=auth_headers_system, timeout=180)
    assert repeated.status_code == 200, repeated.text
    assert FlowProgramRefresh.model_validate_json(repeated.content) == result.model_copy(
        update={"previous_version": saved.version, "changed": 0}
    )
    stale = await flows_client.post(_url(base), headers=auth_headers_system)
    assert stale.status_code == 409, stale.text
    assert await FlowConfig.list_version_strings_by_version_desc(base.flow_id) == [saved.version, base.version]


@pytest.mark.parametrize("patch", ["def run(args, state): return ("], ids=["invalid-syntax"])
async def test_refresh_rejects_broken_branch_without_partial_update(
    flows_client: AsyncClient, auth_headers_system: dict[str, str], base: FlowConfig,
) -> None:
    failed = await flows_client.post(_url(base), headers=auth_headers_system, timeout=180)
    assert failed.status_code == 400, failed.text
    saved = await FlowConfig.current_for_flow(base.flow_id)
    assert saved is not None and saved.version == base.version and saved.content_signature() == base.content_signature()


async def test_refresh_preserves_active_assistant_audience(
    flows_client: AsyncClient, auth_headers_system: dict[str, str], base: FlowConfig, system_user_id: str,
) -> None:
    grant = await FlowConfig.change_assistant_audience(
        base.flow_id, base.version, group_name="test", expected_id=None, issuer_user_id=system_user_id,
    )
    response = await flows_client.post(_url(base), headers=auth_headers_system, timeout=180)
    assert response.status_code == 409, response.text
    current = await AssistantPublication.for_flow(base.flow_id)
    assert current is not None and current.publication_id == grant and current.version == base.version
    assert await FlowConfig.list_version_strings_by_version_desc(base.flow_id) == [base.version]


async def test_refresh_requires_edit_permission(
    flows_client: AsyncClient, auth_headers_system_user2: dict[str, str], base: FlowConfig,
) -> None:
    response = await flows_client.post(_url(base), headers=auth_headers_system_user2)
    assert response.status_code == 403, response.text
    assert await FlowConfig.list_version_strings_by_version_desc(base.flow_id) == [base.version]
