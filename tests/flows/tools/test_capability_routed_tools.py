"""E2E инструментов графа через Sandbox.

Реальная цепочка без моков пайплайна: tool.run → SandboxClient →
gateway → FilesService/S3, TextTransformService или VM выбранного SDK.
Единственный мок — MockLLM через Redis-очередь test scope (канон testing.mdc).
"""

from __future__ import annotations

import json
from io import BytesIO

import pytest
from docx import Document

from apps.flows.src.runners.capability_context import (
    capability_execution_context,
    inherit_execution_context,
)
from apps.flows.src.runners.remote import RemoteSandboxRunner
from apps.flows.src.runtime.exceptions import FlowInterrupt
from apps.flows.src.runtime.tool_call_context import active_tool_call_context
from apps.flows.tools.builtin_catalog import builtin_tools
from apps.flows.tools.files.docx_template import fill_docx_template
from apps.flows.tools.files.files import (
    create_file,
    files_materialize_image_regions,
    read_file,
)
from apps.flows.tools.misc.agent_session_tools import ask_user
from apps.flows.tools.misc.math_tools import calculator
from apps.flows.tools.misc.sandbox_codegen import _codegen_grants, sandbox_codegen
from apps.flows.tools.tables.tables import tables_create, tables_schema
from apps.flows.tools.text.format_text_markdown import format_text_markdown
from apps.flows.tools.text.summarize_text import summarize_text
from apps.flows.tools.web.index_search import web_search
from apps.flows.tools.web.web_browser import browser_page_markdown
from apps.flows.tools.workspace.local_tools import local_shell
from core.clients.sandbox_client import SandboxClient
from core.clients.service_client import ServiceClient
from core.data_tables.models import DataTableSchemaSnapshot
from core.files.create_spec import FileCreateSpec, FileSourceKind, FileSourceRef
from core.files.file_ref import stored_file_ref
from core.files.registry import default_retention_for_source
from core.types import require_json_array, require_json_object
from tests.capabilities.capability_language_helpers import interrupt_capability_code
from tests.core.files.corpus.e2e_helpers import bind_persisted_user
from tests.core.files.corpus.manifest import POSITIVE
from tests.core.files.corpus.read_helpers import store_corpus_in_files_service
from tests.fixtures.s3 import require_s3_configured
from tests.flows.fixtures.state import workflow_state
from tests.sandbox.evidence import FunctionRequest, observe

_HTTP = ServiceClient()
_SANDBOX = SandboxClient(_HTTP)
_PEER_CLIENTS = (_SANDBOX, RemoteSandboxRunner(_SANDBOX))


_EMBEDDED_PDF = "pdf/embedded-images.pdf"
_DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


@pytest.mark.asyncio
@pytest.mark.parametrize("scope", ["flow_asset", "flow_session"])
async def test_tables_create_and_alter_schema(scope: str, unique_id: str, signed_tool_actor: str) -> None:
    require_s3_configured()
    state = workflow_state(flow_id="capability_routed_flow", user_id=signed_tool_actor)
    name = f"sales_{unique_id}"
    created = require_json_object(
        await tables_create.with_dependencies(_PEER_CLIENTS).run(
            {"scope": scope, "name": name, "columns": [{"name": "product", "column_type": "text"}]}, state,
        ),
        "tables_create",
    )
    assert created["scope"] == scope
    assert [file.file_id for file in state.files] == [created["file_id"]]
    assert state.files[0].original_name == f"{name}.sqlite"
    tool = tables_schema.with_dependencies(_PEER_CLIENTS)
    key = {"file_id": created["file_id"]}
    assert await tool.run(key, state) == created["schema"]
    for table in ("data", "other"):
        await tool.run(
            {**key, "table_name": table, "columns": [{"name": "amount", "column_type": "integer"}]}, state,
        )
    schema = DataTableSchemaSnapshot.model_validate(await tool.run(key, state))
    assert schema.flow_id == state.session_flow_id
    assert schema.session_id == (state.session_id if scope == "flow_session" else None)
    assert {table.name for table in schema.tables} == {"data", "other"}
    assert all("amount" in {col.name for col in table.columns} for table in schema.tables)


@pytest.mark.asyncio
@pytest.mark.timeout(120)
async def test_create_file_persists_via_gateway(
    frontend_di,
    unique_id: str,
    system_user_id: str,
) -> None:
    require_s3_configured()
    bind_persisted_user(system_user_id)
    state = workflow_state(flow_id="files_read_e2e_flow", files=[], user_id=system_user_id)
    result = require_json_object(
        await create_file.with_dependencies(_PEER_CLIENTS).run(
            {
                "content": "hello capability",
                "original_name": f"note_{unique_id}.md",
                "content_mode": "raw",
            },
            state,
        ),
        "create_file.result",
    )
    file_id = result.get("file_id")
    assert isinstance(file_id, str) and file_id.strip()
    persisted = await frontend_di.files_service.get(file_id)
    assert persisted is not None
    assert any(
        file_ref.file_id == file_id for file_ref in state.files
    ), "state.files must gain the created FileRef"


@pytest.mark.asyncio
@pytest.mark.timeout(120)
async def test_fill_docx_template_via_gateway(
    frontend_di,
    unique_id: str,
    system_user_id: str,
) -> None:
    require_s3_configured()
    bind_persisted_user(system_user_id)
    buf = BytesIO()
    doc = Document()
    doc.add_paragraph("Hello {{ name }}")
    doc.save(buf)
    spec = FileCreateSpec.model_validate(
        {
            "source_kind": FileSourceKind.PLATFORM_AUXILIARY.value,
            "source_ref": FileSourceRef.model_validate({}).model_dump(),
            "retention": default_retention_for_source(FileSourceKind.PLATFORM_AUXILIARY),
        }
    )
    record = await frontend_di.files_service.create(
        spec,
        buf.getvalue(),
        original_name=f"tpl_{unique_id}.docx",
        content_type=_DOCX_MIME,
    )
    state = workflow_state(
        flow_id="files_read_e2e_flow", files=[stored_file_ref(record)], user_id=system_user_id
    )
    result = require_json_object(
        await fill_docx_template.with_dependencies(_PEER_CLIENTS).run(
            {
                "variables": {"name": "World"},
                "output_original_name": f"filled_{unique_id}.docx",
                "strict": False,
            },
            state,
        ),
        "fill_docx_template.result",
    )
    assert result["success"] is True
    file_id = result.get("file_id")
    assert isinstance(file_id, str) and file_id.strip()
    persisted = await frontend_di.files_service.get(file_id)
    assert persisted is not None
    assert persisted.content_type == _DOCX_MIME
    # Корректность заполнения шаблона покрыта capability-level e2e
    # (tests/capabilities/test_new_capability_handlers.py) — здесь проверяем маршрут.


@pytest.mark.asyncio
@pytest.mark.timeout(120)
async def test_files_materialize_image_regions_via_gateway(
    frontend_di,
    unique_id: str,
    system_user_id: str,
) -> None:
    require_s3_configured()
    bind_persisted_user(system_user_id)
    entry = next(e for e in POSITIVE if e.relative_path == _EMBEDDED_PDF)
    file_ref = await store_corpus_in_files_service(frontend_di, entry, unique_id=unique_id)
    assert file_ref.file_id is not None
    state = workflow_state(flow_id="files_read_e2e_flow", files=[file_ref], user_id=system_user_id)
    result = require_json_object(
        await files_materialize_image_regions.with_dependencies(_PEER_CLIENTS).run(
            {
                "sections": [
                    {
                        "title": "menu",
                        "items": [
                            {
                                "name": "dish",
                                "photo": {
                                    "file_id": file_ref.file_id,
                                    "page": 0,
                                    "x0": 0.1,
                                    "y0": 0.1,
                                    "x1": 0.6,
                                    "y1": 0.6,
                                },
                            }
                        ],
                    }
                ],
                "attachment_file_ids": [file_ref.file_id],
            },
            state,
        ),
        "files_materialize_image_regions.result",
    )
    sections = require_json_array(result["sections"], "sections")
    items = require_json_array(
        require_json_object(sections[0], "sections[0]")["items"], "items"
    )
    photo = require_json_object(
        require_json_object(items[0], "items[0]")["photo"], "photo"
    )
    crop_file_id = photo.get("file_id")
    assert isinstance(crop_file_id, str) and crop_file_id.strip()
    assert await frontend_di.files_service.get(crop_file_id) is not None


@pytest.mark.asyncio
@pytest.mark.timeout(120)
async def test_summarize_text_via_gateway(
    sandbox_service,
    mock_llm_redis,
    system_user_id: str,
) -> None:
    _ = sandbox_service
    bind_persisted_user(system_user_id)
    await mock_llm_redis([{"type": "text", "content": "Коротко о главном."}])
    state = workflow_state(flow_id="capability_routed_flow", user_id=system_user_id)
    result = require_json_object(
        await summarize_text.with_dependencies(_PEER_CLIENTS).run({"text": "Длинный текст " * 50}, state),
        "summarize_text.result",
    )
    assert result["summary"] == "Коротко о главном."


@pytest.mark.asyncio
@pytest.mark.timeout(120)
async def test_format_text_markdown_via_gateway(
    sandbox_service,
    mock_llm_redis,
    system_user_id: str,
) -> None:
    _ = sandbox_service
    bind_persisted_user(system_user_id)
    await mock_llm_redis([{"type": "text", "content": "# Заголовок\n\nТекст."}])
    state = workflow_state(flow_id="capability_routed_flow", user_id=system_user_id)
    result = require_json_object(
        await format_text_markdown.with_dependencies(_PEER_CLIENTS).run({"text": "заголовок текст"}, state),
        "format_text_markdown.result",
    )
    assert result["markdown"] == "# Заголовок\n\nТекст."


@pytest.mark.asyncio
@pytest.mark.timeout(300)
@pytest.mark.sandbox_vm(build="codegen")
@pytest.mark.parametrize("ready", [False, True], ids=["generate", "ready"])
@pytest.mark.parametrize(
    "language,entrypoint,code",
    [
        ("python", "run", 'async def run(args, state):\n    return {"echo": args["x"]}'),
        (
            "javascript",
            "run",
            "async function run(args, state) {\n  return {echo: args.x};\n}",
        ),
        (
            "typescript",
            "run",
            "async function run(args: any, state: any): Promise<any> {\n  return {echo: args.x};\n}",
        ),
        (
            "go",
            "Run",
            "package main\n\nfunc Run(args map[string]any, state map[string]any) (any, error) {\n    return map[string]any{\"echo\": args[\"x\"]}, nil\n}",
        ),
        (
            "csharp",
            "Run",
            "using System.Collections.Generic;\nusing System.Threading.Tasks;\n\nasync Task<object?> Run(Dictionary<string, object?> args, Dictionary<string, object?> state)\n{\n    return new Dictionary<string, object?> { [\"echo\"] = args[\"x\"] };\n}",
        ),
    ],
)
async def test_sandbox_codegen_tool_via_gateway(
    sandbox_services,
    mock_llm_redis,
    system_user_id: str,
    request: FunctionRequest,
    ready: bool,
    language: str,
    entrypoint: str,
    code: str,
) -> None:
    """Оба входа инструмента графа проходят через Sandbox и VM выбранного SDK."""
    _ = sandbox_services
    bind_persisted_user(system_user_id)
    if not ready:
        await mock_llm_redis([{"type": "text", "content": json.dumps({"code": code})}])
    result = require_json_object(
        await sandbox_codegen.with_dependencies(_PEER_CLIENTS).run(
            {
                **({"code": code} if ready else {"task": "echo x back"}),
                "language": language,
                "entrypoint": entrypoint,
                "run_args": {"x": 7},
                "max_iterations": 1,
            },
            workflow_state(flow_id="capability_routed_flow", user_id=system_user_id),
        ),
        "sandbox_codegen.result",
    )
    assert result["success"] is True
    assert result["language"] == language
    assert result["result"] == {"echo": 7}
    assert result["attempts"] == 1
    assert result["final_code"] == code
    observe(request, language, sandbox_codegen.name, "ready" if ready else "generate")


@pytest.mark.asyncio
@pytest.mark.timeout(180)
async def test_sandbox_codegen_tool_merges_returned_state(
    sandbox_service,
    mock_llm_redis,
    system_user_id: str,
) -> None:
    """Изменения возвращаются штатной дельтой без исходного состояния агента."""
    _ = sandbox_service
    bind_persisted_user(system_user_id)
    code = (
        'async def run(args, state):\n'
        '    state["variables"]["from_code"] = "yes"\n'
        '    return {"done": True}'
    )
    await mock_llm_redis(
        [{"type": "text", "content": json.dumps({"code": code})}]
    )
    state = workflow_state(flow_id="capability_routed_flow", user_id=system_user_id)
    state.variables["private_marker"] = "do_not_echo"
    result = require_json_object(
        await sandbox_codegen.with_dependencies(_PEER_CLIENTS).run(
            {
                "task": "write marker into state.variables",
                "language": "python",
                "entrypoint": "run",
                "max_iterations": 2,
            },
            state,
        ),
        "sandbox_codegen.result",
    )
    assert result["success"] is True
    assert "state" not in result
    delta = require_json_object(result["state_delta"], "sandbox_codegen.state_delta")
    assert delta["variables_set"] == {"from_code": "yes"}
    assert "do_not_echo" not in str(result)


@pytest.mark.asyncio
@pytest.mark.timeout(180)
async def test_sandbox_codegen_tool_raises_flow_interrupt(
    sandbox_service,
    mock_llm_redis,
    system_user_id: str,
) -> None:
    """Код зовёт flow.ask_user в sandbox → interrupt конверт → FlowInterrupt в туле."""
    _ = sandbox_service
    bind_persisted_user(system_user_id)
    code = interrupt_capability_code("python")
    await mock_llm_redis(
        [{"type": "text", "content": json.dumps({"code": code})}]
    )
    state = workflow_state(flow_id="capability_routed_flow", user_id=system_user_id)
    with active_tool_call_context(
        tool_name=sandbox_codegen.name, tool_call_id="ask", node_id="agent", state=state,
        available_tools=(sandbox_codegen, ask_user),
    ), pytest.raises(FlowInterrupt):
        _ = await sandbox_codegen.with_dependencies(_PEER_CLIENTS).run(
            {
                "task": "ask the user a question",
                "language": "python",
                "entrypoint": "run",
                "max_iterations": 1,
            },
            state,
        )


@pytest.mark.no_test_doubles
@pytest.mark.no_service_client_patch
@pytest.mark.asyncio
async def test_codegen_only_delegates_reviewed_wave_tools(system_user_id: str) -> None:
    bind_persisted_user(system_user_id)
    state = workflow_state(flow_id="capability_routed_flow", user_id=system_user_id)
    state.variables["allowed_capabilities"] = ["files.create", "tools.local_shell"]
    assert await _codegen_grants(state) == []
    with active_tool_call_context(
        tool_name=sandbox_codegen.name, tool_call_id="selection", node_id="agent", state=state,
        available_tools=(
            sandbox_codegen, create_file, local_shell, ask_user, read_file.with_dependencies(_PEER_CLIENTS),
            calculator, web_search, browser_page_markdown, builtin_tools()["rag_search"],
            builtin_tools()["wiki_get_page"], builtin_tools()["wiki_get_markdown"],
        ),
    ):
        assert await _codegen_grants(state) == [
            "files.read", "flow.ask_user", "tools.browser_page_markdown", "tools.calculator",
            "tools.rag_search", "tools.web_search", "wiki.get_markdown", "wiki.get_page",
        ]
        assert await _codegen_grants(state.model_copy()) == []
    assert await _codegen_grants(state) == []


@pytest.mark.asyncio
async def test_codegen_excludes_configured_tools_and_broad_parents(system_user_id: str) -> None:
    bind_persisted_user(system_user_id)
    state = workflow_state(flow_id="capability_routed_flow", user_id=system_user_id)
    configured = read_file.with_defaults({"vision_prompt": "Extract totals"}).with_dependencies(_PEER_CLIENTS)
    with active_tool_call_context(
        tool_name=sandbox_codegen.name, tool_call_id="selection", node_id="agent", state=state,
        available_tools=(sandbox_codegen, configured),
    ):
        assert await _codegen_grants(state) == []
        parent = capability_execution_context(state, allowed_capabilities=["sandbox.codegen", "files.read"])
        with inherit_execution_context(parent), pytest.raises(ValueError, match="tools.sandbox_codegen"):
            await sandbox_codegen.with_dependencies(_PEER_CLIENTS).run({"task": "Use files.read"}, state)
        parent = capability_execution_context(
            state, allowed_capabilities=["tools.sandbox_codegen", "sandbox.codegen", "files.read"],
        )
        with inherit_execution_context(parent), pytest.raises(PermissionError, match="explicit SDK scope"):
            await sandbox_codegen.with_dependencies(_PEER_CLIENTS).run({"task": "Use files.read"}, state)
