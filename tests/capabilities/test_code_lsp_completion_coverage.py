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


def _request(
    language: CapabilityLanguage, source: str, unique_id: str
) -> CodeLspSessionCreateRequest:
    base = session_request(language, unique_id)
    return base.model_copy(update={"source": source, "variable_keys": [_VARIABLE_KEY]})


_FILES_SNAKE = (
    ("files.", "create"),
    ("files.", "read"),
    ("files.", "edit"),
    ("files.", "replace"),
    ("files.", "delete"),
    ("files.", "list"),
    ("files.", "glob"),
    ("files.", "grep"),
    ("files.", "get_bytes"),
)

_FILES_PASCAL = (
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
    *_FILES_SNAKE,
    ("http.", "get"),
    ("http.", "request"),
    ("state.", "session_id"),
    ("state.", "response"),
    ("state.", "variables"),
    ('args["', "file_id"),
    ('variables["', _VARIABLE_KEY),
)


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
    *_FILES_SNAKE,
    ("http.", "get"),
    ("state.", "session_id"),
    ("state.", "variables"),
    ("variables.", _VARIABLE_KEY),
)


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
    *_FILES_PASCAL,
)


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
    *_FILES_PASCAL,
)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("language", "source", "expectations"),
    [
        pytest.param("python", _PYTHON_SOURCE, _PYTHON_COMPLETIONS, id="python"),
        pytest.param("typescript", _TYPESCRIPT_SOURCE, _TYPESCRIPT_COMPLETIONS, id="typescript"),
        pytest.param("go", _GO_SOURCE, _GO_COMPLETIONS, id="go"),
        pytest.param("csharp", _CSHARP_SOURCE, _CSHARP_COMPLETIONS, id="csharp"),
    ],
)
async def test_lsp_completion_coverage(
    language: CapabilityLanguage,
    source: str,
    expectations: tuple[tuple[str, str], ...],
    sandbox_services: dict[str, str],
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    auth_token_system: str,
    unique_id: str,
) -> None:
    _ = sandbox_services
    request = _request(language, source, unique_id)
    session = await create_code_lsp_session(flows_client_http, auth_headers_system, request)
    async with connect_code_lsp_ws(auth_token_system, session.ws_path) as rpc:
        _ = await rpc.initialize(session)
        await rpc.did_open(session, source)
        await rpc.wait_completions(session.document_uri, source, expectations, timeout=20.0)
