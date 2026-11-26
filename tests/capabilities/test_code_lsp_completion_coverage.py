"""Покрытие автокомплита code_node LSP: библиотеки, variables, state, SDK — живые language servers.

Проверяет то, что видит разработчик агента в редакторе: разрешённые библиотеки
резолвятся с настоящими типами, SDK-неймспейсы несут все методы манифеста,
`variables`/`args`/`state` типизированы ключами сессии.
"""

from __future__ import annotations

from collections.abc import Mapping

import pytest
from httpx2 import AsyncClient

from core.capabilities.models import CapabilityLanguage, CodeLspSessionCreateRequest
from tests.capabilities.code_lsp_helpers import (
    connect_code_lsp_ws,
    create_code_lsp_session,
    session_request,
)

pytestmark = pytest.mark.timeout(300)

_VARIABLE_KEY = "var_coverage_key"


def _request(language: CapabilityLanguage, source: str, unique_id: str) -> CodeLspSessionCreateRequest:
    base = session_request(language, unique_id)
    return base.model_copy(update={"source": source, "variable_keys": [_VARIABLE_KEY]})


_PYTHON_SOURCE = (
    "import pandas\n"
    "import docx\n"
    "import pydantic\n"
    "import numpy\n"
    "import openpyxl\n"
    "import yaml\n"
    "import rapidfuzz\n"
    "import jsonschema\n"
    "import markdown\n"
    "import croniter\n"
    "import segno\n"
    "import jwt\n"
    "import phonenumbers\n"
    "\n"
    "async def run(args, state):\n"
    "    probe_pandas = pandas.DataFrame()\n"
    "    probe_docx = docx.Document()\n"
    "    probe_pydantic = pydantic.BaseModel\n"
    "    probe_numpy = numpy.array([])\n"
    "    probe_openpyxl = openpyxl.Workbook()\n"
    "    probe_yaml = yaml.safe_load('{}')\n"
    "    probe_rapidfuzz = rapidfuzz.fuzz\n"
    "    probe_jsonschema = jsonschema.validate({}, {})\n"
    "    probe_markdown = markdown.markdown('#')\n"
    "    probe_croniter = croniter.croniter('0 9 * * 1-5')\n"
    "    probe_segno = segno.make('x')\n"
    "    probe_jwt = jwt.encode({}, 'k')\n"
    "    probe_phonenumbers = phonenumbers.parse('+70000000000')\n"
    "    probe_files = await files.create(content='x', original_name='probe.txt')\n"
    "    probe_http = await http.get(url='https://example.com')\n"
    "    probe_state = state.session_id\n"
    '    probe_args = args["file_id"]\n'
    '    probe_vars = variables["var_coverage_key"]\n'
    "    return probe_pandas\n"
)

_PYTHON_COMPLETIONS: tuple[tuple[str, str], ...] = (
    ("pandas.", "DataFrame"),
    ("pandas.", "read_csv"),
    ("docx.", "Document"),
    ("pydantic.", "BaseModel"),
    ("numpy.", "array"),
    ("openpyxl.", "Workbook"),
    ("yaml.", "safe_load"),
    ("rapidfuzz.", "fuzz"),
    ("jsonschema.", "validate"),
    ("markdown.", "markdown"),
    ("croniter.", "croniter"),
    ("segno.", "make"),
    ("jwt.", "encode"),
    ("phonenumbers.", "parse"),
    ("files.", "create"),
    ("files.", "read"),
    ("files.", "edit"),
    ("files.", "replace"),
    ("files.", "delete"),
    ("files.", "list"),
    ("files.", "glob"),
    ("files.", "grep"),
    ("files.", "get_bytes"),
    ("http.", "get"),
    ("http.", "request"),
    ("state.", "session_id"),
    ("state.", "response"),
    ("state.", "variables"),
    ('args["', "file_id"),
    ('variables["', _VARIABLE_KEY),
)


@pytest.mark.asyncio
async def test_python_lsp_completion_coverage(
    sandbox_services: dict[str, str],
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    auth_token_system: str,
    unique_id: str,
    code_lsp_toolchains_ready: None,
) -> None:
    _ = sandbox_services, code_lsp_toolchains_ready
    request = _request("python", _PYTHON_SOURCE, unique_id)
    session = await create_code_lsp_session(flows_client_http, auth_headers_system, request)
    async with connect_code_lsp_ws(auth_token_system, session.ws_path) as rpc:
        _ = await rpc.initialize(session)
        await rpc.did_open(session, _PYTHON_SOURCE)
        missing: list[str] = []
        for needle, expected in _PYTHON_COMPLETIONS:
            try:
                _ = await rpc.wait_completion_containing(
                    session.document_uri, _PYTHON_SOURCE, needle, expected, timeout=20.0
                )
            except AssertionError as exc:
                missing.append(f"{needle!r} -> {expected!r}: {exc}")
        assert not missing, "python completions missing:\n" + "\n".join(missing)


_TYPESCRIPT_SOURCE = (
    "import { z } from 'zod';\n"
    "import lodash from 'lodash';\n"
    "import YAML from 'yaml';\n"
    "import { v4 as uuidv4 } from 'uuid';\n"
    "\n"
    "async function run(args, state) {\n"
    "  const probeZod = z.object({});\n"
    "  const probeLodash = lodash.get(args, 'x');\n"
    "  const probeYaml = YAML.parse('a: 1');\n"
    "  const probeBuffer = Buffer.from('x');\n"
    "  const probeFiles = await files.create({ content: 'x', original_name: 'probe.txt' });\n"
    "  const probeHttp = await http.get({ url: 'https://example.com' });\n"
    "  const probeState = state.session_id;\n"
    "  const probeVars = variables.var_coverage_key;\n"
    "  return null;\n"
    "}\n"
)

_TYPESCRIPT_COMPLETIONS: tuple[tuple[str, str], ...] = (
    ("z.", "object"),
    ("z.", "string"),
    ("lodash.", "get"),
    ("YAML.", "parse"),
    ("YAML.", "stringify"),
    ("Buffer.", "from"),
    ("Buffer.", "alloc"),
    ("files.", "create"),
    ("files.", "read"),
    ("files.", "edit"),
    ("files.", "replace"),
    ("files.", "delete"),
    ("files.", "list"),
    ("files.", "glob"),
    ("files.", "grep"),
    ("files.", "get_bytes"),
    ("http.", "get"),
    ("state.", "session_id"),
    ("state.", "variables"),
    ("variables.", _VARIABLE_KEY),
)


@pytest.mark.asyncio
async def test_typescript_lsp_completion_coverage(
    sandbox_services: dict[str, str],
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    auth_token_system: str,
    unique_id: str,
    code_lsp_toolchains_ready: None,
) -> None:
    _ = sandbox_services, code_lsp_toolchains_ready
    request = _request("typescript", _TYPESCRIPT_SOURCE, unique_id)
    session = await create_code_lsp_session(flows_client_http, auth_headers_system, request)
    async with connect_code_lsp_ws(auth_token_system, session.ws_path) as rpc:
        _ = await rpc.initialize(session)
        await rpc.did_open(session, _TYPESCRIPT_SOURCE)
        missing: list[str] = []
        for needle, expected in _TYPESCRIPT_COMPLETIONS:
            try:
                _ = await rpc.wait_completion_containing(
                    session.document_uri, _TYPESCRIPT_SOURCE, needle, expected, timeout=20.0
                )
            except AssertionError as exc:
                missing.append(f"{needle!r} -> {expected!r}: {exc}")
        assert not missing, "typescript completions missing:\n" + "\n".join(missing)


_GO_SOURCE = (
    "package main\n"
    "\n"
    "import (\n"
    '\t"encoding/json"\n'
    '\t"strings"\n'
    ")\n"
    "\n"
    "func run(args map[string]any, state map[string]any) (any, error) {\n"
    "\tprobeJson := json.Marshal\n"
    "\tprobeStrings := strings.Contains\n"
    "\tprobeFiles := files.Create\n"
    "\t_ = variables\n"
    "\t_, _, _ = probeJson, probeStrings, probeFiles\n"
    "\treturn nil, nil\n"
    "}\n"
)

_GO_COMPLETIONS: tuple[tuple[str, str], ...] = (
    ("json.", "Marshal"),
    ("strings.", "Contains"),
    ("files.", "Create"),
    ("files.", "Read"),
    ("files.", "Edit"),
    ("files.", "Replace"),
    ("files.", "Delete"),
    ("files.", "List"),
    ("files.", "Glob"),
    ("files.", "Grep"),
    ("files.", "GetBytes"),
)


@pytest.mark.asyncio
async def test_go_lsp_completion_coverage(
    sandbox_services: dict[str, str],
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    auth_token_system: str,
    unique_id: str,
    code_lsp_toolchains_ready: None,
) -> None:
    _ = sandbox_services, code_lsp_toolchains_ready
    request = _request("go", _GO_SOURCE, unique_id)
    session = await create_code_lsp_session(flows_client_http, auth_headers_system, request)
    async with connect_code_lsp_ws(auth_token_system, session.ws_path) as rpc:
        _ = await rpc.initialize(session)
        await rpc.did_open(session, _GO_SOURCE)
        missing: list[str] = []
        for needle, expected in _GO_COMPLETIONS:
            try:
                _ = await rpc.wait_completion_containing(
                    session.document_uri, _GO_SOURCE, needle, expected, timeout=20.0
                )
            except AssertionError as exc:
                missing.append(f"{needle!r} -> {expected!r}: {exc}")
        assert not missing, "go completions missing:\n" + "\n".join(missing)


_CSHARP_SOURCE = (
    "using System.Collections.Generic;\n"
    "using System.Text.Json;\n"
    "using System.Threading.Tasks;\n"
    "\n"
    "Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)\n"
    "{\n"
    "    var probeJson = JsonSerializer.Serialize(args);\n"
    "    var probeFiles = files.Create(new Dictionary<string, object?>());\n"
    "    var probeVars = variables;\n"
    "    return Task.FromResult<object?>(null);\n"
    "}\n"
)

_CSHARP_COMPLETIONS: tuple[tuple[str, str], ...] = (
    ("JsonSerializer.", "Serialize"),
    ("files.", "Create"),
    ("files.", "Read"),
    ("files.", "Edit"),
    ("files.", "Replace"),
    ("files.", "Delete"),
    ("files.", "List"),
    ("files.", "Glob"),
    ("files.", "Grep"),
    ("files.", "GetBytes"),
)


@pytest.mark.asyncio
async def test_csharp_lsp_completion_coverage(
    sandbox_services: dict[str, str],
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    auth_token_system: str,
    unique_id: str,
    code_lsp_toolchains_ready: None,
) -> None:
    _ = sandbox_services, code_lsp_toolchains_ready
    request = _request("csharp", _CSHARP_SOURCE, unique_id)
    session = await create_code_lsp_session(flows_client_http, auth_headers_system, request)
    async with connect_code_lsp_ws(auth_token_system, session.ws_path) as rpc:
        _ = await rpc.initialize(session)
        await rpc.did_open(session, _CSHARP_SOURCE)
        missing: list[str] = []
        for needle, expected in _CSHARP_COMPLETIONS:
            try:
                _ = await rpc.wait_completion_containing(
                    session.document_uri, _CSHARP_SOURCE, needle, expected, timeout=20.0
                )
            except AssertionError as exc:
                missing.append(f"{needle!r} -> {expected!r}: {exc}")
        assert not missing, "csharp completions missing:\n" + "\n".join(missing)
