from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Sequence

import pytest
from httpx2 import AsyncClient

from core.clients.flow_ui_client import FlowUIClient, FlowUIClientError
from core.models.identity_models import Company, User
from core.models.sandbox_month import INCLUDED_MS, SandboxMonth
from core.sandbox.guest.providers import parse_sandbox_toml
from core.types import JsonObject
from core.ui_document.protocol import STATE_ARTIFACT_ID
from core.utils.time import utcnow
from core.utils.tokens import get_token_service
from scripts.testing.ports import local_ports
from tests.fixtures.ai_provider_defaults import make_test_company
from tests.fixtures.auth import set_test_company_member_roles
from tests.fixtures.s3 import require_s3_configured
from tests.sandbox.guest.http_helpers import (
    code_agent_headers,
    code_agent_logs,
    code_agent_status_files,
    ensure_code_agent_catalog,
    example_a2a_python_bytes,
    example_cli_node_bytes,
    example_echo_cli_bytes,
    example_effects_cli_bytes,
    example_fail_cli_bytes,
    example_interrupt_cli_bytes,
    example_llm_cli_bytes,
    example_lua_project,
    example_main_py_bytes,
    example_node_project,
    example_ruby_project,
    rebuild_code_agent,
    upload_code_agent_file,
)

pytestmark = [
    pytest.mark.sandbox_vm,
    pytest.mark.e2e,
    pytest.mark.real_taskiq,
    pytest.mark.timeout(180, func_only=True),
]

MockLlmQueue = Callable[[Sequence[object]], Awaitable[None]]

FLOWS_BASE_URL = "http://localhost:9001/flows"

INTERFACE = {
    "start_page_id": "main",
    "pages": [
        {
            "page_id": "main",
            "title": "Code agent",
            "blocks": [
                {"type": "conversation", "block_id": "conversation"},
            ],
        }
    ],
}

ECHO_CODE = (
    "async def run(args, state):\n"
    "    content = state.get('content')\n"
    "    if not isinstance(content, str):\n"
    "        raise ValueError('content required')\n"
    "    state['response'] = f\"ECHO:{content}\"\n"
    "    return state\n"
)

MERGE_CODE = (
    "async def run(args, state):\n"
    "    content = state.get('content')\n"
    "    response = state.get('response')\n"
    "    if not isinstance(content, str):\n"
    "        raise ValueError('content required')\n"
    "    if not isinstance(response, str):\n"
    "        raise ValueError('response required')\n"
    '    merged = f"{content}|{response}"\n'
    "    state['merged'] = merged\n"
    "    state['response'] = merged\n"
    "    return state\n"
)


async def _seed_source(
    flows_client_http: AsyncClient,
    headers: dict[str, str],
    *,
    flow_id: str,
    node_id: str,
    original_name: str,
    content: bytes,
    invoke_argv: list[str],
    language: str = "python",
    invoke_kind: str = "cli",
    invoke_listen_port: int | None = None,
) -> str:
    catalog_id = await ensure_code_agent_catalog(
        flows_client_http, headers, flow_id=flow_id, node_id=node_id
    )
    _ = await upload_code_agent_file(
        flows_client_http,
        headers,
        flow_id=flow_id,
        node_id=node_id,
        original_name=original_name,
        content=content,
    )
    program_id = await rebuild_code_agent(
        flows_client_http,
        headers,
        flow_id=flow_id,
        node_id=node_id,
        invoke_argv=invoke_argv,
        language=language,
        invoke_kind=invoke_kind,
        invoke_listen_port=invoke_listen_port,
    )
    assert len(program_id) == 64
    _ = catalog_id
    return program_id


async def _seed_agent(
    flows_client_http: AsyncClient,
    headers: dict[str, str],
    *,
    flow_id: str,
    node_id: str,
) -> str:
    return await _seed_source(
        flows_client_http,
        headers,
        flow_id=flow_id,
        node_id=node_id,
        original_name="main.py",
        content=example_main_py_bytes(),
        invoke_argv=["python3", "main.py"],
    )


async def _send_expect_invoke_failure(sdk: FlowUIClient, prompt: str) -> None:
    try:
        turn = await sdk.send(prompt)
    except FlowUIClientError:
        return
    if turn.status != "failed":
        raise AssertionError(f"expected failed FlowUI turn, got {turn.status}")


@pytest.mark.asyncio
async def test_code_agent_example_flow_ui_client(
    flows_client_http: AsyncClient,
    office_service,
    sandbox_service,
    auth_headers_system: dict[str, str],
    unique_id: str,
) -> None:
    _ = office_service, sandbox_service
    require_s3_configured()
    headers = code_agent_headers(auth_headers_system)
    flow_id = f"ca_ex_{unique_id}"
    node_id = "agent"
    invoke_argv = ["python3", "main.py"]
    create = await flows_client_http.post(
        "/flows/api/v1/flows/",
        headers=headers,
        json={
            "flow_id": flow_id,
            "name": flow_id,
            "entry": node_id,
            "nodes": {
                node_id: {
                    "node_type": "code_agent",
                    "language": "python",
                    "invoke_kind": "cli",
                    "invoke_argv": invoke_argv,
                }
            },
            "edges": [{"from_node": node_id, "to_node": None}],
            "interface": INTERFACE,
        },
    )
    assert create.status_code == 200, create.text
    _ = await _seed_agent(
        flows_client_http,
        headers,
        flow_id=flow_id,
        node_id=node_id,
    )
    sdk = FlowUIClient(FLOWS_BASE_URL, flow_id=flow_id, headers=headers, timeout=120.0)
    _ = await sdk.open(context_id=f"ctx-ca-{unique_id}")
    prompt = f"hello-{unique_id}"
    turn = await sdk.send(prompt)
    assert turn.status == "completed"
    assert prompt in turn.response


@pytest.mark.asyncio
async def test_code_agent_composition_with_remote_flow_and_code(
    flows_client_http: AsyncClient,
    office_service,
    sandbox_service,
    auth_headers_system: dict[str, str],
    unique_id: str,
    test_a2a_sample: str,
) -> None:
    _ = office_service, sandbox_service
    require_s3_configured()
    headers = code_agent_headers(auth_headers_system)
    flow_id = f"ca_comp_{unique_id}"
    invoke_argv = ["python3", "main.py"]
    create = await flows_client_http.post(
        "/flows/api/v1/flows/",
        headers=headers,
        json={
            "flow_id": flow_id,
            "name": flow_id,
            "entry": "agent_a",
            "nodes": {
                "agent_a": {
                    "node_type": "code_agent",
                    "language": "python",
                    "invoke_kind": "cli",
                    "invoke_argv": invoke_argv,
                },
                "agent_b": {
                    "node_type": "code_agent",
                    "language": "python",
                    "invoke_kind": "cli",
                    "invoke_argv": invoke_argv,
                },
                "remote": {
                    "node_type": "remote_flow",
                    "url": test_a2a_sample,
                    "headers": {"X-API-Key": "test-api-key-12345"},
                    "branch_id": "default",
                },
                "merge": {"node_type": "code", "code": MERGE_CODE},
            },
            "edges": [
                {"from_node": "agent_a", "to_node": "agent_b"},
                {"from_node": "agent_b", "to_node": "remote"},
                {"from_node": "remote", "to_node": "merge"},
                {"from_node": "merge", "to_node": None},
            ],
            "interface": INTERFACE,
        },
    )
    assert create.status_code == 200, create.text
    program_id_a = await _seed_agent(flows_client_http, headers, flow_id=flow_id, node_id="agent_a")
    program_id_b = await _seed_agent(flows_client_http, headers, flow_id=flow_id, node_id="agent_b")
    assert program_id_a == program_id_b
    sdk = FlowUIClient(FLOWS_BASE_URL, flow_id=flow_id, headers=headers, timeout=120.0)
    _ = await sdk.open(context_id=f"ctx-comp-{unique_id}")
    prompt = f"comp-{unique_id}"
    turn = await sdk.send(prompt)
    assert turn.status == "completed"
    assert f"{prompt}|Echo: {prompt}" in turn.response
    status_a = await flows_client_http.get(
        f"/flows/api/v1/flows/{flow_id}/nodes/agent_a/code-agent",
        headers=headers,
        params={"branch_id": "default"},
    )
    status_b = await flows_client_http.get(
        f"/flows/api/v1/flows/{flow_id}/nodes/agent_b/code-agent",
        headers=headers,
        params={"branch_id": "default"},
    )
    assert status_a.status_code == 200, status_a.text
    assert status_b.status_code == 200, status_b.text
    assert status_a.json()["catalog_id"] != status_b.json()["catalog_id"]


@pytest.mark.asyncio
async def test_code_agent_node_cli(
    flows_client_http: AsyncClient,
    office_service: object,
    sandbox_service: object,
    auth_headers_system: dict[str, str],
    unique_id: str,
) -> None:
    _ = office_service, sandbox_service
    require_s3_configured()
    headers = code_agent_headers(auth_headers_system)
    flow_id = f"ca_node_{unique_id}"
    node_id = "agent"
    create = await flows_client_http.post(
        "/flows/api/v1/flows/",
        headers=headers,
        json={
            "flow_id": flow_id,
            "name": flow_id,
            "entry": node_id,
            "nodes": {
                node_id: {
                    "node_type": "code_agent",
                    "language": "node",
                    "invoke_kind": "cli",
                    "invoke_argv": ["node", "main.js"],
                }
            },
            "edges": [{"from_node": node_id, "to_node": None}],
            "interface": INTERFACE,
        },
    )
    assert create.status_code == 200, create.text
    _ = await _seed_source(
        flows_client_http,
        headers,
        flow_id=flow_id,
        node_id=node_id,
        original_name="main.js",
        content=example_cli_node_bytes(),
        invoke_argv=["node", "main.js"],
        language="node",
    )
    sdk = FlowUIClient(FLOWS_BASE_URL, flow_id=flow_id, headers=headers, timeout=120.0)
    _ = await sdk.open(context_id=f"ctx-node-{unique_id}")
    prompt = f"hello-node-{unique_id}"
    turn = await sdk.send(prompt)
    assert turn.status == "completed"
    assert prompt in turn.response


@pytest.mark.asyncio
async def test_code_agent_python_a2a_repeated_calls(
    flows_client_http: AsyncClient,
    office_service: object,
    sandbox_service: object,
    auth_headers_system: dict[str, str],
    unique_id: str,
) -> None:
    _ = office_service, sandbox_service
    require_s3_configured()
    headers = code_agent_headers(auth_headers_system)
    flow_id = f"ca_a2a_{unique_id}"
    node_id = "agent"
    (listen_port,) = local_ports(1)
    create = await flows_client_http.post(
        "/flows/api/v1/flows/",
        headers=headers,
        json={
            "flow_id": flow_id,
            "name": flow_id,
            "entry": node_id,
            "nodes": {
                node_id: {
                    "node_type": "code_agent",
                    "language": "python",
                    "invoke_kind": "a2a",
                    "invoke_listen_port": listen_port,
                    "invoke_argv": ["python3", "server.py"],
                }
            },
            "edges": [{"from_node": node_id, "to_node": None}],
            "interface": INTERFACE,
        },
    )
    assert create.status_code == 200, create.text
    _ = await _seed_source(
        flows_client_http,
        headers,
        flow_id=flow_id,
        node_id=node_id,
        original_name="server.py",
        content=example_a2a_python_bytes(),
        invoke_argv=["python3", "server.py"],
        invoke_kind="a2a",
        invoke_listen_port=listen_port,
    )
    sdk = FlowUIClient(FLOWS_BASE_URL, flow_id=flow_id, headers=headers, timeout=120.0)
    _ = await sdk.open(context_id=f"ctx-a2a-{unique_id}")
    prompt = f"hello-a2a-{unique_id}"
    turn = await sdk.send(prompt)
    assert turn.status == "completed"
    assert prompt in turn.response
    second = await sdk.send(f"second-{unique_id}")
    assert second.status == "completed"
    assert f"second-{unique_id}" in second.response


@pytest.mark.asyncio
async def test_code_then_code_agent(
    flows_client_http: AsyncClient,
    office_service: object,
    sandbox_service: object,
    auth_headers_system: dict[str, str],
    unique_id: str,
) -> None:
    _ = office_service, sandbox_service
    require_s3_configured()
    headers = code_agent_headers(auth_headers_system)
    flow_id = f"ca_c2a_{unique_id}"
    invoke_argv = ["python3", "main.py"]
    create = await flows_client_http.post(
        "/flows/api/v1/flows/",
        headers=headers,
        json={
            "flow_id": flow_id,
            "name": flow_id,
            "entry": "echo",
            "nodes": {
                "echo": {"node_type": "code", "code": ECHO_CODE},
                "agent": {
                    "node_type": "code_agent",
                    "language": "python",
                    "invoke_kind": "cli",
                    "invoke_argv": invoke_argv,
                },
            },
            "edges": [
                {"from_node": "echo", "to_node": "agent"},
                {"from_node": "agent", "to_node": None},
            ],
            "interface": INTERFACE,
        },
    )
    assert create.status_code == 200, create.text
    url = f"/flows/api/v1/flows/{flow_id}"
    snapshot = await flows_client_http.get(url, headers=headers)
    assert snapshot.status_code == 200, snapshot.text
    program_id = snapshot.json()["nodes"]["echo"]["program_id"]
    assert len(program_id) == 64
    project = await _seed_agent(flows_client_http, headers, flow_id=flow_id, node_id="agent")
    updated = await flows_client_http.get(url, headers=headers)
    assert updated.status_code == 200, updated.text
    nodes = updated.json()["nodes"]
    assert nodes["echo"]["program_id"] == program_id
    assert nodes["agent"]["program_id"] == project != program_id
    sdk = FlowUIClient(FLOWS_BASE_URL, flow_id=flow_id, headers=headers, timeout=120.0)
    _ = await sdk.open(context_id=f"ctx-c2a-{unique_id}")
    prompt = f"c2a-{unique_id}"
    turn = await sdk.send(prompt)
    assert turn.status == "completed"
    assert prompt in turn.response


@pytest.mark.asyncio
async def test_code_agent_then_code(
    flows_client_http: AsyncClient,
    office_service: object,
    sandbox_service: object,
    auth_headers_system: dict[str, str],
    unique_id: str,
) -> None:
    _ = office_service, sandbox_service
    require_s3_configured()
    headers = code_agent_headers(auth_headers_system)
    flow_id = f"ca_a2c_{unique_id}"
    invoke_argv = ["python3", "main.py"]
    create = await flows_client_http.post(
        "/flows/api/v1/flows/",
        headers=headers,
        json={
            "flow_id": flow_id,
            "name": flow_id,
            "entry": "agent",
            "nodes": {
                "agent": {
                    "node_type": "code_agent",
                    "language": "python",
                    "invoke_kind": "cli",
                    "invoke_argv": invoke_argv,
                },
                "merge": {"node_type": "code", "code": MERGE_CODE},
            },
            "edges": [
                {"from_node": "agent", "to_node": "merge"},
                {"from_node": "merge", "to_node": None},
            ],
            "interface": INTERFACE,
        },
    )
    assert create.status_code == 200, create.text
    _ = await _seed_agent(flows_client_http, headers, flow_id=flow_id, node_id="agent")
    sdk = FlowUIClient(FLOWS_BASE_URL, flow_id=flow_id, headers=headers, timeout=120.0)
    _ = await sdk.open(context_id=f"ctx-a2c-{unique_id}")
    prompt = f"a2c-{unique_id}"
    turn = await sdk.send(prompt)
    assert turn.status == "completed"
    assert f"{prompt}|{prompt}" in turn.response


@pytest.mark.asyncio
async def test_code_agent_python_and_node_same_graph(
    flows_client_http: AsyncClient,
    office_service: object,
    sandbox_service: object,
    auth_headers_system: dict[str, str],
    unique_id: str,
) -> None:
    _ = office_service, sandbox_service
    require_s3_configured()
    headers = code_agent_headers(auth_headers_system)
    flow_id = f"ca_pn_{unique_id}"
    create = await flows_client_http.post(
        "/flows/api/v1/flows/",
        headers=headers,
        json={
            "flow_id": flow_id,
            "name": flow_id,
            "entry": "py",
            "nodes": {
                "py": {
                    "node_type": "code_agent",
                    "language": "python",
                    "invoke_kind": "cli",
                    "invoke_argv": ["python3", "main.py"],
                },
                "nd": {
                    "node_type": "code_agent",
                    "language": "node",
                    "invoke_kind": "cli",
                    "invoke_argv": ["node", "main.js"],
                },
            },
            "edges": [
                {"from_node": "py", "to_node": "nd"},
                {"from_node": "nd", "to_node": None},
            ],
            "interface": INTERFACE,
        },
    )
    assert create.status_code == 200, create.text
    _ = await _seed_source(
        flows_client_http,
        headers,
        flow_id=flow_id,
        node_id="py",
        original_name="main.py",
        content=example_main_py_bytes(),
        invoke_argv=["python3", "main.py"],
    )
    _ = await _seed_source(
        flows_client_http,
        headers,
        flow_id=flow_id,
        node_id="nd",
        original_name="main.js",
        content=example_cli_node_bytes(),
        invoke_argv=["node", "main.js"],
        language="node",
    )
    sdk = FlowUIClient(FLOWS_BASE_URL, flow_id=flow_id, headers=headers, timeout=120.0)
    _ = await sdk.open(context_id=f"ctx-pn-{unique_id}")
    prompt = f"py-node-{unique_id}"
    turn = await sdk.send(prompt)
    assert turn.status == "completed"
    assert prompt in turn.response


@pytest.mark.asyncio
async def test_code_agent_fail_cli_logs(
    flows_client_http: AsyncClient,
    office_service: object,
    sandbox_service: object,
    auth_headers_system: dict[str, str],
    unique_id: str,
) -> None:
    _ = office_service, sandbox_service
    require_s3_configured()
    headers = code_agent_headers(auth_headers_system)
    flow_id = f"ca_fail_{unique_id}"
    node_id = "agent"
    create = await flows_client_http.post(
        "/flows/api/v1/flows/",
        headers=headers,
        json={
            "flow_id": flow_id,
            "name": flow_id,
            "entry": node_id,
            "nodes": {
                node_id: {
                    "node_type": "code_agent",
                    "language": "python",
                    "invoke_kind": "cli",
                    "invoke_argv": ["python3", "main.py"],
                }
            },
            "edges": [{"from_node": node_id, "to_node": None}],
            "interface": INTERFACE,
        },
    )
    assert create.status_code == 200, create.text
    _ = await _seed_source(
        flows_client_http,
        headers,
        flow_id=flow_id,
        node_id=node_id,
        original_name="main.py",
        content=example_fail_cli_bytes(),
        invoke_argv=["python3", "main.py"],
    )
    sdk = FlowUIClient(FLOWS_BASE_URL, flow_id=flow_id, headers=headers, timeout=120.0)
    _ = await sdk.open(context_id=f"ctx-fail-{unique_id}")
    await _send_expect_invoke_failure(sdk, f"fail-{unique_id}")
    logs = await code_agent_logs(flows_client_http, headers, flow_id=flow_id, node_id=node_id)
    serialized = "\n".join(str(item) for item in logs)
    assert "guest.invoke.failed" in serialized
    assert "guest fail_cli" in serialized


@pytest.mark.asyncio
async def test_code_agent_publication_billing_blocked(
    flows_client_http: AsyncClient,
    office_service: object,
    sandbox_service: object,
    frontend_di,
    unique_id: str,
) -> None:
    _ = office_service, sandbox_service
    require_s3_configured()
    company_id = f"co_guest_zero_{unique_id}"
    user_id = f"u_guest_zero_{unique_id}"
    company = make_test_company(
        company_id=company_id,
        name="Zero guest",
        owner_user_id=user_id,
        members={user_id: ["owner", "admin"]},
        balance=0.0,
        subdomain=f"zg{unique_id[:12]}",
    )
    user = User(
        user_id=user_id,
        name="Zero Guest",
        emails=[f"{user_id}@test.com"],
        companies={company_id: ["owner", "admin"]},
        active_company_id=company_id,
        groups=["admin"],
    )
    await Company.set(company)
    await User.set(user)
    await set_test_company_member_roles(
        frontend_di.authz_service,
        company_id=company_id,
        user_id=user_id,
        roles=["owner", "admin"],
    )
    # Нулевой баланс блокирует публикацию только после исчерпания включённого времени.
    _ = await SandboxMonth.set(SandboxMonth(
        sandbox_month_id=SandboxMonth.key(company_id, utcnow()),
        elapsed_us=INCLUDED_MS * 1000,
    ))
    assert (await SandboxMonth.allowance(company_id)).remaining_ms == 0
    token = get_token_service().create_token(user_id, company_id=company_id)
    headers = code_agent_headers({"Authorization": f"Bearer {token}"})
    flow_id = f"ca_bill_{unique_id}"
    node_id = "agent"
    invoke_argv = ["python3", "main.py"]
    create = await flows_client_http.post(
        "/flows/api/v1/flows/",
        headers=headers,
        json={
            "flow_id": flow_id,
            "name": flow_id,
            "entry": node_id,
            "nodes": {
                node_id: {
                    "node_type": "code_agent",
                    "language": "python",
                    "invoke_kind": "cli",
                    "invoke_argv": invoke_argv,
                }
            },
            "edges": [{"from_node": node_id, "to_node": None}],
            "interface": INTERFACE,
        },
    )
    assert create.status_code == 200, create.text
    _ = await ensure_code_agent_catalog(
        flows_client_http, headers, flow_id=flow_id, node_id=node_id
    )
    # Упаковка готового Python-файла не выполняет код. Биллинг проверяет время сборки.
    files = {
        "sandbox.toml": (
            b'[build]\nsteps = [["python3", "build.py"]]\noutputs = ["main.py"]\n'
            b'[invoke]\nkind = "cli"\nargv = ["python3", "main.py"]\n'
        ),
        "build.py": b'from shutil import copyfile\ncopyfile("source.py", "main.py")\n',
        "source.py": example_main_py_bytes(),
    }
    for filename, content in files.items():
        _ = await upload_code_agent_file(
            flows_client_http, headers, flow_id=flow_id, node_id=node_id,
            original_name=filename, content=content,
        )
    response = await flows_client_http.post(
        f"/flows/api/v1/flows/{flow_id}/nodes/{node_id}/code-agent/rebuild",
        headers=headers, params={"branch_id": "default"},
        json={"language": "python", "invoke_kind": "cli", "invoke_argv": invoke_argv},
    )
    assert response.status_code == 403, response.text
    assert response.json()["error_code"] == "billing_balance_blocked"


@pytest.mark.asyncio
async def test_llm_node_then_code_agent(
    flows_client_http: AsyncClient,
    office_service: object,
    sandbox_service: object,
    auth_headers_system: dict[str, str],
    mock_llm_redis: MockLlmQueue,
    unique_id: str,
) -> None:
    _ = office_service, sandbox_service
    require_s3_configured()
    headers = code_agent_headers(auth_headers_system)
    flow_id = f"ca_llm_{unique_id}"
    llm_text = f"llm-out-{unique_id}"
    await mock_llm_redis(
        [
            {"type": "text", "content": llm_text},
            {"type": "text", "content": llm_text},
            {"type": "text", "content": f"summary-{unique_id}"},
        ]
    )
    create = await flows_client_http.post(
        "/flows/api/v1/flows/",
        headers=headers,
        json={
            "flow_id": flow_id,
            "name": flow_id,
            "entry": "think",
            "nodes": {
                "think": {
                    "node_type": "llm_node",
                    "prompt": "Отвечай кратко.",
                    "tools": [],
                    "llm": {"provider": "mock", "model": "mock-gpt-4"},
                },
                "agent": {
                    "node_type": "code_agent",
                    "language": "python",
                    "invoke_kind": "cli",
                    "invoke_argv": ["python3", "main.py"],
                },
            },
            "edges": [
                {"from_node": "think", "to_node": "agent"},
                {"from_node": "agent", "to_node": None},
            ],
            "interface": INTERFACE,
        },
    )
    assert create.status_code == 200, create.text
    _ = await _seed_agent(flows_client_http, headers, flow_id=flow_id, node_id="agent")
    sdk = FlowUIClient(FLOWS_BASE_URL, flow_id=flow_id, headers=headers, timeout=120.0)
    _ = await sdk.open(context_id=f"ctx-llm-{unique_id}")
    prompt = f"llm-{unique_id}"
    turn = await sdk.send(prompt)
    assert turn.status == "completed"
    assert prompt in turn.response or llm_text in turn.response


@pytest.mark.asyncio
async def test_code_agent_llm_capability(
    flows_client_http: AsyncClient,
    office_service: object,
    sandbox_service: object,
    auth_headers_system: dict[str, str],
    mock_llm_redis: MockLlmQueue,
    unique_id: str,
) -> None:
    _ = office_service, sandbox_service
    require_s3_configured()
    headers = code_agent_headers(auth_headers_system)
    flow_id = f"ca_gllm_{unique_id}"
    node_id = "agent"
    llm_text = f"guest-llm-{unique_id}"
    await mock_llm_redis(
        [
            {"type": "text", "content": llm_text},
            {"type": "text", "content": f"summary-{unique_id}"},
        ]
    )
    create = await flows_client_http.post(
        "/flows/api/v1/flows/",
        headers=headers,
        json={
            "flow_id": flow_id,
            "name": flow_id,
            "entry": node_id,
            "nodes": {
                node_id: {
                    "node_type": "code_agent",
                    "language": "python",
                    "invoke_kind": "cli",
                    "invoke_argv": ["python3", "main.py"],
                }
            },
            "edges": [{"from_node": node_id, "to_node": None}],
            "interface": INTERFACE,
        },
    )
    assert create.status_code == 200, create.text
    _ = await _seed_source(
        flows_client_http,
        headers,
        flow_id=flow_id,
        node_id=node_id,
        original_name="main.py",
        content=example_llm_cli_bytes(),
        invoke_argv=["python3", "main.py"],
    )
    sdk = FlowUIClient(FLOWS_BASE_URL, flow_id=flow_id, headers=headers, timeout=120.0)
    _ = await sdk.open(context_id=f"ctx-gllm-{unique_id}")
    turn = await sdk.send(f"ask-{unique_id}")
    assert turn.status == "completed"
    assert llm_text in turn.response


@pytest.mark.asyncio
async def test_code_agent_interrupt(
    flows_client_http: AsyncClient,
    office_service: object,
    sandbox_service: object,
    auth_headers_system: dict[str, str],
    unique_id: str,
) -> None:
    _ = office_service, sandbox_service
    require_s3_configured()
    headers = code_agent_headers(auth_headers_system)
    flow_id = f"ca_int_{unique_id}"
    node_id = "agent"
    create = await flows_client_http.post(
        "/flows/api/v1/flows/",
        headers=headers,
        json={
            "flow_id": flow_id,
            "name": flow_id,
            "entry": node_id,
            "nodes": {
                node_id: {
                    "node_type": "code_agent",
                    "language": "python",
                    "invoke_kind": "cli",
                    "invoke_argv": ["python3", "main.py"],
                }
            },
            "edges": [{"from_node": node_id, "to_node": None}],
            "interface": INTERFACE,
        },
    )
    assert create.status_code == 200, create.text
    _ = await _seed_source(
        flows_client_http,
        headers,
        flow_id=flow_id,
        node_id=node_id,
        original_name="main.py",
        content=example_interrupt_cli_bytes(),
        invoke_argv=["python3", "main.py"],
    )
    sdk = FlowUIClient(FLOWS_BASE_URL, flow_id=flow_id, headers=headers, timeout=120.0)
    _ = await sdk.open(context_id=f"ctx-int-{unique_id}")
    prompt = f"need-help-{unique_id}"
    turn = await sdk.send(prompt)
    assert turn.status == "input-required"
    status = turn.task["status"]
    assert isinstance(status, dict)
    message = status["message"]
    assert isinstance(message, dict)
    metadata = message["metadata"]
    assert isinstance(metadata, dict)
    interrupt = metadata["platform_interrupt"]
    assert isinstance(interrupt, dict)
    body = interrupt["body"]
    assert isinstance(body, dict)
    assert body["kind"] == "user_message"
    assert body["question"] == prompt


@pytest.mark.asyncio
async def test_code_agent_platform_effects(
    flows_client_http: AsyncClient,
    office_service: object,
    sandbox_service: object,
    auth_headers_system: dict[str, str],
    unique_id: str,
) -> None:
    _ = office_service, sandbox_service
    require_s3_configured()
    headers = code_agent_headers(auth_headers_system)
    flow_id = f"ca_fx_{unique_id}"
    node_id = "agent"
    create = await flows_client_http.post(
        "/flows/api/v1/flows/",
        headers=headers,
        json={
            "flow_id": flow_id,
            "name": flow_id,
            "entry": node_id,
            "nodes": {
                node_id: {
                    "node_type": "code_agent",
                    "language": "python",
                    "invoke_kind": "cli",
                    "invoke_argv": ["python3", "main.py"],
                }
            },
            "edges": [{"from_node": node_id, "to_node": None}],
            "interface": INTERFACE,
        },
    )
    assert create.status_code == 200, create.text
    _ = await _seed_source(
        flows_client_http,
        headers,
        flow_id=flow_id,
        node_id=node_id,
        original_name="main.py",
        content=example_effects_cli_bytes(),
        invoke_argv=["python3", "main.py"],
    )
    sdk = FlowUIClient(FLOWS_BASE_URL, flow_id=flow_id, headers=headers, timeout=120.0)
    _ = await sdk.open(context_id=f"ctx-fx-{unique_id}")
    prompt = f"fx-{unique_id}"
    turn = await sdk.send(prompt)
    assert turn.status == "completed"
    assert prompt in turn.response


@pytest.mark.asyncio
@pytest.mark.timeout(600, func_only=True)
async def test_code_agent_published_python3_cli(
    flows_client_http: AsyncClient,
    office_service: object,
    sandbox_service: object,
    auth_headers_system: dict[str, str],
    unique_id: str,
) -> None:
    _ = office_service, sandbox_service
    require_s3_configured()
    headers = code_agent_headers(auth_headers_system)
    flow_id = f"ca_dpy_{unique_id}"
    node_id = "agent"
    create = await flows_client_http.post(
        "/flows/api/v1/flows/",
        headers=headers,
        json={
            "flow_id": flow_id,
            "name": flow_id,
            "entry": node_id,
            "nodes": {
                node_id: {
                    "node_type": "code_agent",
                    "language": "python",
                    "invoke_kind": "cli",
                    "invoke_argv": ["python3", "main.py"],
                }
            },
            "edges": [{"from_node": node_id, "to_node": None}],
            "interface": INTERFACE,
        },
    )
    assert create.status_code == 200, create.text
    _ = await ensure_code_agent_catalog(
        flows_client_http, headers, flow_id=flow_id, node_id=node_id
    )
    await upload_code_agent_file(
        flows_client_http,
        headers,
        flow_id=flow_id,
        node_id=node_id,
        original_name="main.py",
        content=example_echo_cli_bytes(),
    )
    program_id = await rebuild_code_agent(
        flows_client_http,
        headers,
        flow_id=flow_id,
        node_id=node_id,
        invoke_argv=["python3", "main.py"],
    )
    assert len(program_id) == 64
    sdk = FlowUIClient(FLOWS_BASE_URL, flow_id=flow_id, headers=headers, timeout=600.0)
    _ = await sdk.open(context_id=f"ctx-dpy-{unique_id}")
    prompt = f"hello-program-{unique_id}"
    turn = await sdk.send(prompt)
    assert turn.status == "completed"
    assert prompt in turn.response


SET_TICKET_CODE = (
    "async def run(args, state):\n"
    "    content = state.get('content')\n"
    "    if not isinstance(content, str):\n"
    "        raise ValueError('content required')\n"
    "    state['ticket'] = content\n"
    "    return state\n"
)

MAPPING_CLI = b"""import json
import os
import sys

ticket = os.environ.get("TICKET")
if ticket is None or ticket.strip() == "":
    raise RuntimeError("TICKET is required")
raw = os.environ.get("PLATFORM_A2A_METADATA")
if raw is None or raw.strip() == "":
    raise RuntimeError("PLATFORM_A2A_METADATA is required")
metadata = json.loads(raw)
if not isinstance(metadata, dict):
    raise RuntimeError("PLATFORM_A2A_METADATA must be an object")
guest_state = metadata.get("state")
if not isinstance(guest_state, dict):
    raise RuntimeError("metadata.state must be an object")
if guest_state.get("ticket") != ticket:
    raise RuntimeError("metadata.state.ticket mismatch")
extra = " ".join(sys.argv[1:])
sys.stdout.write(json.dumps({"text": extra, "echo_ticket": ticket}, ensure_ascii=False))
sys.stdout.write("\\n")
"""

MAPPING_INTERFACE = {
    "start_page_id": "main",
    "pages": [
        {
            "page_id": "main",
            "title": "Code agent",
            "blocks": [
                {"type": "conversation", "block_id": "conversation"},
                {"type": "text", "block_id": "ticket-view", "markdown": "{ticket}"},
                {"type": "text", "block_id": "echo-view", "markdown": "{echo_ticket}"},
            ],
        }
    ],
}


@pytest.mark.asyncio
async def test_code_agent_guest_env_and_metadata_to_output_mapping(
    flows_client_http: AsyncClient,
    office_service,
    sandbox_service,
    auth_headers_system: dict[str, str],
    unique_id: str,
) -> None:
    _ = office_service, sandbox_service
    require_s3_configured()
    headers = code_agent_headers(auth_headers_system)
    flow_id = f"ca_map_{unique_id}"
    node_id = "agent"
    create = await flows_client_http.post(
        "/flows/api/v1/flows/",
        headers=headers,
        json={
            "flow_id": flow_id,
            "name": flow_id,
            "entry": "seed",
            "nodes": {
                "seed": {"node_type": "code", "code": SET_TICKET_CODE},
                node_id: {
                    "node_type": "code_agent",
                    "language": "python",
                    "invoke_kind": "cli",
                    "invoke_argv": ["python3", "main.py"],
                    "guest_env": {"TICKET": "@state:ticket"},
                    "metadata_template": '{"state": "@state"}',
                    "output_mapping": {"echo_ticket": "echo_ticket"},
                },
            },
            "edges": [
                {"from_node": "seed", "to_node": node_id},
                {"from_node": node_id, "to_node": None},
            ],
            "interface": MAPPING_INTERFACE,
        },
    )
    assert create.status_code == 200, create.text
    _ = await _seed_source(
        flows_client_http,
        headers,
        flow_id=flow_id,
        node_id=node_id,
        original_name="main.py",
        content=MAPPING_CLI,
        invoke_argv=["python3", "main.py"],
    )
    sdk = FlowUIClient(FLOWS_BASE_URL, flow_id=flow_id, headers=headers, timeout=120.0)
    _ = await sdk.open(context_id=f"ctx-map-{unique_id}")
    prompt = f"ticket-{unique_id}"
    turn = await sdk.send(prompt)
    assert turn.status == "completed"
    assert prompt in turn.response
    assert any(artifact["artifactId"] == STATE_ARTIFACT_ID for artifact in turn.artifacts)
    assert sdk.state.get("ticket") == prompt, sdk.state
    assert sdk.state.get("echo_ticket") == prompt, sdk.state


@pytest.mark.asyncio
@pytest.mark.network
@pytest.mark.usefixtures("wiki_service_http")
@pytest.mark.timeout(600, func_only=True)
@pytest.mark.parametrize(("project", "source", "expected"), [
    pytest.param(example_ruby_project, "*{title}*", "<strong>{title}</strong>", id="ruby"),
    pytest.param(example_lua_project, "*{title}*", "Words: 1", id="lua"),
    pytest.param(example_node_project, "See https://example.org/{title}", "Links: https://example.org/{title}", id="npm"),
])
async def test_code_agent_project_tool(
    project: Callable[[], dict[str, bytes]],
    source: str,
    expected: str,
    flows_client_http: AsyncClient,
    office_service: object,
    sandbox_service: object,
    auth_headers_system: dict[str, str],
    unique_id: str,
    mock_llm_redis: MockLlmQueue,
    mock_llm_capture: Callable[[], Awaitable[list[JsonObject]]],
) -> None:
    """Publish a nested project and verify the program and Wiki results in the next model request."""
    _ = office_service, sandbox_service
    require_s3_configured()
    headers = code_agent_headers(auth_headers_system)
    files = project()
    manifest = parse_sandbox_toml(files["sandbox.toml"])
    argv = manifest.invoke.argv
    assert manifest.language and argv and manifest.invoke.kind == "cli"
    language = manifest.language
    flow_id = f"ca_{language}_{unique_id}"
    tool = {
        "node_type": "code_agent",
        "tool_id": "report",
        "language": language,
        "invoke_kind": "cli",
        "invoke_argv": argv,
        "description": "Produce a report for the given text",
        "parameters_schema": {
            "type": "object",
            "properties": {"content": {"type": "string"}},
            "required": ["content"],
        },
    }
    create = await flows_client_http.post(
        "/flows/api/v1/flows/",
        headers=headers,
        json={
            "flow_id": flow_id,
            "name": flow_id,
            "entry": "main",
            "nodes": {"main": {"node_type": "llm_node", "prompt": "Use report to render the input.", "tools": [tool]}},
            "edges": [{"from_node": "main", "to_node": None}],
            "interface": INTERFACE,
        },
    )
    assert create.status_code == 200, create.text
    _ = await ensure_code_agent_catalog(flows_client_http, headers, flow_id=flow_id, node_id="report")
    for name, content in files.items():
        _ = await upload_code_agent_file(
            flows_client_http, headers, flow_id=flow_id, node_id="report",
            original_name=name, content=content,
        )
    _, uploaded = await code_agent_status_files(
        flows_client_http, headers, flow_id=flow_id, node_id="report",
    )
    assert sorted((item.relative_path, item.file_size) for item in uploaded) == sorted(
        (name, len(content)) for name, content in files.items()
    )
    program = await rebuild_code_agent(
        flows_client_http, headers, flow_id=flow_id, node_id="report", language=language, invoke_argv=argv,
    )
    snapshot = await flows_client_http.get(f"/flows/api/v1/flows/{flow_id}", headers=headers)
    assert snapshot.status_code == 200, snapshot.text
    nodes = snapshot.json()["nodes"]
    assert set(nodes) == {"main"}
    assert nodes["main"]["tools"][0]["program_id"] == program
    title = f"Guest{unique_id.replace('_', '')}"
    await mock_llm_redis([
        {"type": "tool_call", "tool": "report", "args": {"content": source.format(title=title)}},
        {"type": "text", "content": "Rendered."},
    ])
    base = str(flows_client_http.base_url).rstrip("/")
    sdk = FlowUIClient(f"{base}/flows", flow_id=flow_id, headers=headers, timeout=300.0)
    _ = await sdk.open(context_id=f"ctx-{language}-{unique_id}")
    turn = await sdk.send("Render the report")
    assert turn.status == "completed", turn.status
    assert turn.response.strip() == "Rendered."
    calls = await mock_llm_capture()
    assert len(calls) == 2
    messages = json.dumps(calls[1]["messages"])
    assert expected.format(title=title) in messages, messages
    assert "Wiki notices: 0" in messages
    logs = await code_agent_logs(flows_client_http, headers, flow_id=flow_id, node_id="report")
    assert [item["event"] for item in logs if isinstance(item, dict)].count("guest.invoke.completed") == 1
