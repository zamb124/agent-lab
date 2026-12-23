"""E2E: привычные библиотеки и синтаксис isolated code runners."""

from __future__ import annotations

import base64

import pytest

from tests.fixtures.sandbox import sandbox_policy
from tests.sandbox.publication import SandboxActor, SandboxSdk

pytestmark = pytest.mark.timeout(180)


@pytest.mark.asyncio
async def test_python_execute_csv_json_pathlib(library_sdk: SandboxSdk, sdk_actor: SandboxActor) -> None:
    code = (
        "import csv\n"
        "import json\n"
        "from pathlib import Path\n"
        "\n"
        "async def run(args, state):\n"
        "    joined = (Path('reports') / 'export.csv').as_posix()\n"
        "    suffix = Path('export.csv').suffix\n"
        '    rows = list(csv.reader(["a,b", "1,2"]))\n'
        "    payload = json.dumps({'rows': rows, 'path': joined, 'suffix': suffix})\n"
        "    return json.loads(payload)\n"
    )
    body = await library_sdk.run("python", code, actor=sdk_actor, policy=sandbox_policy(30), timeout=60)
    assert body.status == "completed", body.error
    result = body.result
    assert isinstance(result, dict)
    assert result["suffix"] == ".csv"
    assert result["path"] == "reports/export.csv"
    assert result["rows"] == [["a", "b"], ["1", "2"]]


@pytest.mark.asyncio
async def test_python_execute_pandas_dataframe(library_sdk: SandboxSdk, sdk_actor: SandboxActor) -> None:
    code = (
        "import pandas\n"
        "\n"
        "async def run(args, state):\n"
        "    frame = pandas.DataFrame({'n': [1, 2]})\n"
        "    return {'rows': int(len(frame)), 'sum': int(frame['n'].sum())}\n"
    )
    body = await library_sdk.run(
        "python", code,
        actor=sdk_actor, policy=sandbox_policy(60, memory_mb=512), timeout=90,
    )
    assert body.status == "completed", body.error
    assert body.result == {"rows": 2, "sum": 3}


@pytest.mark.asyncio
async def test_python_execute_zipfile_bs4_email(library_sdk: SandboxSdk, sdk_actor: SandboxActor) -> None:
    code = (
        "import zipfile\n"
        "from email.message import EmailMessage\n"
        "from io import BytesIO\n"
        "from bs4 import BeautifulSoup\n"
        "\n"
        "async def run(args, state):\n"
        "    buffer = BytesIO()\n"
        "    with zipfile.ZipFile(buffer, 'w') as archive:\n"
        "        archive.writestr('a.txt', 'hello')\n"
        "    message = EmailMessage()\n"
        "    message['Subject'] = 'hi'\n"
        "    soup = BeautifulSoup('<p>ok</p>', 'html.parser')\n"
        "    return {\n"
        "        'zip_files': zipfile.ZipFile(BytesIO(buffer.getvalue())).namelist(),\n"
        "        'subject': str(message['Subject']),\n"
        "        'text': soup.get_text(),\n"
        "    }\n"
    )
    body = await library_sdk.run("python", code, actor=sdk_actor, policy=sandbox_policy(30), timeout=60)
    assert body.status == "completed", body.error
    assert body.result == {"zip_files": ["a.txt"], "subject": "hi", "text": "ok"}


_MULTIPLE_FUNCTIONS = (
    "def helper(args, state):\n"
    "    return {'who': 'helper'}\n"
    "\n"
    "async def run(args, state):\n"
    "    return {'who': 'run'}\n"
)


@pytest.mark.asyncio
@pytest.mark.parametrize(("code", "stage", "kind", "message"), [
    pytest.param(
        "import requests\n\nasync def run(args, state):\n    return {'ok': True}\n",
        "security", "SandboxPolicyViolation", "import is not allowed in SDK: requests", id="requests",
    ),
    pytest.param(
        "from apps.flows.src.runtime.exceptions import FlowInterrupt\n\n"
        "async def run(args, state):\n    raise FlowInterrupt(question='nope')\n",
        "security", "SandboxPolicyViolation", "import is not allowed in SDK: apps.flows.src.runtime.exceptions",
        id="internal-import",
    ),
    pytest.param(
        _MULTIPLE_FUNCTIONS, "build", "RuntimeError",
        "specify a unique entrypoint when declaring multiple functions", id="ambiguous-entrypoint",
    ),
])
async def test_python_rejects_invalid_publication(
    library_sdk: SandboxSdk, sdk_actor: SandboxActor, code: str, stage: str, kind: str, message: str,
) -> None:
    source = library_sdk.source("python", code, sdk_actor, policy=sandbox_policy(30))
    publication = await library_sdk.client.validate(source, timeout=30)
    assert publication.valid is False and publication.program_id is None
    error = publication.error
    assert error is not None
    assert (error.service, error.stage, error.exception_type) == ("sandbox", stage, kind)
    assert message in error.message
    assert (error.request_id, error.trace_id) == (sdk_actor.request_id, sdk_actor.trace_id)


@pytest.mark.asyncio
async def test_python_execute_raise_flowinterrupt(library_sdk: SandboxSdk, sdk_actor: SandboxActor) -> None:
    code = (
        "async def run(args, state):\n"
        "    raise FlowInterrupt(question='Need a name')\n"
    )
    body = await library_sdk.run("python", code, actor=sdk_actor, policy=sandbox_policy(30), timeout=60)
    assert body.status == "interrupted", body
    interrupt = body.interrupt
    assert interrupt is not None
    assert interrupt.kind == "user_message"
    assert interrupt.body["question"] == "Need a name"


@pytest.mark.asyncio
@pytest.mark.parametrize("entrypoint", ["helper", "run"])
async def test_python_explicit_entrypoint(library_sdk: SandboxSdk, sdk_actor: SandboxActor, entrypoint: str) -> None:
    response = await library_sdk.run(
        "python", _MULTIPLE_FUNCTIONS, actor=sdk_actor, entrypoint=entrypoint, policy=sandbox_policy(30), timeout=60,
    )
    assert response.status == "completed", response.error
    assert response.result == {"who": entrypoint}


@pytest.mark.asyncio
async def test_python_import_wiki_sdk_module(sdk: SandboxSdk, sdk_actor: SandboxActor) -> None:
    code = (
        "import wiki\n"
        "from files import read\n"
        "\n"
        "async def run(args, state):\n"
        "    return {\n"
        "        'wiki_create': callable(wiki.create_page),\n"
        "        'files_read': callable(read),\n"
        "    }\n"
    )
    body = await sdk.run("python", code, actor=sdk_actor, policy=sandbox_policy(30), timeout=60)
    assert body.status == "completed", body.error
    assert body.result == {"wiki_create": True, "files_read": True}


@pytest.mark.asyncio
async def test_javascript_json_date_map(library_sdk: SandboxSdk, sdk_actor: SandboxActor) -> None:
    code = (
        "async function run(args, state) {\n"
        "  const parsed = JSON.parse('{\"n\": 1}');\n"
        "  const stamp = new Date('2020-01-01T00:00:00.000Z').toISOString();\n"
        "  const mapped = new Map([['k', 2]]);\n"
        "  return {n: parsed.n, stamp, mapped: mapped.get('k')};\n"
        "}\n"
    )
    body = await library_sdk.run("javascript", code, actor=sdk_actor, policy=sandbox_policy(30), timeout=60)
    assert body.status == "completed", body.error
    assert body.result == {"n": 1, "stamp": "2020-01-01T00:00:00.000Z", "mapped": 2}


@pytest.mark.asyncio
async def test_javascript_lodash_static_import(library_sdk: SandboxSdk, sdk_actor: SandboxActor) -> None:
    code = (
        "import lodash from 'lodash';\n"
        "\n"
        "async function run(args, state) {\n"
        "  return {sum: lodash.sum([1, 2, 3])};\n"
        "}\n"
    )
    body = await library_sdk.run("javascript", code, actor=sdk_actor, policy=sandbox_policy(30), timeout=60)
    assert body.status == "completed", body.error
    assert body.result == {"sum": 6}


@pytest.mark.asyncio
async def test_javascript_uuid_date_fns_and_crypto(library_sdk: SandboxSdk, sdk_actor: SandboxActor) -> None:
    code = (
        "import { v4 } from 'uuid';\n"
        "import { format } from 'date-fns';\n"
        "\n"
        "async function run(args, state) {\n"
        "  const id = v4();\n"
        "  const day = format(new Date(Date.UTC(2020, 0, 2)), 'yyyy-MM-dd');\n"
        "  const hex = crypto.getRandomValues(new Uint8Array(4)).length;\n"
        "  return {uuid: id.length === 36, day, hex, cloned: structuredClone({n: 1}).n};\n"
        "}\n"
    )
    body = await library_sdk.run("javascript", code, actor=sdk_actor, policy=sandbox_policy(30), timeout=60)
    assert body.status == "completed", body.error
    assert body.result == {"uuid": True, "day": "2020-01-02", "hex": 4, "cloned": 1}


@pytest.mark.asyncio
async def test_csharp_json_serializer_roundtrip(library_sdk: SandboxSdk, sdk_actor: SandboxActor) -> None:
    code = (
        "using System.Collections.Generic;\n"
        "using System.Text.Json;\n"
        "using System.Threading.Tasks;\n\n"
        "async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)\n"
        "{\n"
        "    var json = JsonSerializer.Serialize(new Dictionary<string, int> { [\"n\"] = 1 });\n"
        "    return new Dictionary<string, object?> { [\"json\"] = json };\n"
        "}\n"
    )
    body = await library_sdk.run("csharp", code, actor=sdk_actor, policy=sandbox_policy(30), timeout=60)
    assert body.status == "completed", body.error
    result = body.result
    assert isinstance(result, dict)
    json_text = result.get("json")
    assert isinstance(json_text, str)
    assert '"n":1' in json_text.replace(" ", "")


@pytest.mark.asyncio
async def test_python_execute_frozenset_hash_slice_and_stdlib(library_sdk: SandboxSdk, sdk_actor: SandboxActor) -> None:
    code = (
        "import hmac\n"
        "import secrets\n"
        "import tomllib\n"
        "from contextlib import nullcontext\n"
        "\n"
        "async def run(args, state):\n"
        "    frozen = frozenset({1, 2})\n"
        "    with nullcontext():\n"
        "        parsed = tomllib.loads('n = 1\\n')\n"
        "    return {\n"
        "        'frozen': sorted(frozen),\n"
        "        'hashed': hash('x') == hash('x'),\n"
        "        'sliced': list(range(5)[slice(1, 3)]),\n"
        "        'hex': hmac.new(b'k', b'm', 'sha256').hexdigest()[:8],\n"
        "        'token_len': len(secrets.token_hex(4)),\n"
        "        'toml_n': parsed['n'],\n"
        "    }\n"
    )
    body = await library_sdk.run("python", code, actor=sdk_actor, policy=sandbox_policy(30), timeout=60)
    assert body.status == "completed", body.error
    result = body.result
    assert isinstance(result, dict)
    assert result["frozen"] == [1, 2]
    assert result["hashed"] is True
    assert result["sliced"] == [1, 2]
    assert isinstance(result["hex"], str) and len(result["hex"]) == 8
    assert result["token_len"] == 8
    assert result["toml_n"] == 1


@pytest.mark.asyncio
async def test_javascript_typed_array_and_intl(library_sdk: SandboxSdk, sdk_actor: SandboxActor) -> None:
    code = (
        "async function run(args, state) {\n"
        "  const bytes = new Uint8Array(new ArrayBuffer(2));\n"
        "  bytes[0] = 7;\n"
        "  const formatted = new Intl.NumberFormat('en-US').format(1234);\n"
        "  return {len: bytes.byteLength, first: bytes[0], formatted};\n"
        "}\n"
    )
    body = await library_sdk.run("javascript", code, actor=sdk_actor, policy=sandbox_policy(30), timeout=60)
    assert body.status == "completed", body.error
    assert body.result == {"len": 2, "first": 7, "formatted": "1,234"}


@pytest.mark.asyncio
async def test_csharp_regex_ismatch(library_sdk: SandboxSdk, sdk_actor: SandboxActor) -> None:
    code = (
        "using System.Collections.Generic;\n"
        "using System.Text.RegularExpressions;\n"
        "using System.Threading.Tasks;\n\n"
        "async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)\n"
        "{\n"
        "    return new Dictionary<string, object?> { [\"ok\"] = Regex.IsMatch(\"abc123\", @\"\\d+\") };\n"
        "}\n"
    )
    body = await library_sdk.run("csharp", code, actor=sdk_actor, policy=sandbox_policy(30), timeout=60)
    assert body.status == "completed", body.error
    result = body.result
    assert isinstance(result, dict)
    assert result.get("ok") is True


@pytest.mark.asyncio
async def test_go_execute_encoding_xml(library_sdk: SandboxSdk, sdk_actor: SandboxActor) -> None:
    code = (
        "package main\n\n"
        'import "encoding/xml"\n\n'
        "func run(args map[string]any, state map[string]any) (any, error) {\n"
        "    type row struct {\n"
        "        XMLName xml.Name `xml:\"row\"`\n"
        "        Name    string   `xml:\"name\"`\n"
        "    }\n"
        "    payload, err := xml.Marshal(row{Name: \"ok\"})\n"
        "    if err != nil {\n"
        "        return nil, err\n"
        "    }\n"
        "    return map[string]any{\"xml\": string(payload)}, nil\n"
        "}\n"
    )
    body = await library_sdk.run("go", code, actor=sdk_actor, policy=sandbox_policy(30), timeout=60)
    assert body.status == "completed", body.error
    result = body.result
    assert isinstance(result, dict)
    assert "<name>ok</name>" in str(result.get("xml"))


@pytest.mark.asyncio
async def test_python_native_classes_and_extended_libraries(library_sdk: SandboxSdk, sdk_actor: SandboxActor) -> None:
    code = (
        "from pydantic import BaseModel\n"
        "from jinja2 import Template\n"
        "from rapidfuzz import fuzz\n"
        "\n"
        "class Row(BaseModel):\n"
        "    name: str\n"
        "    count: int\n"
        "\n"
        "    def base_label(self) -> str:\n"
        "        return self.name\n"
        "\n"
        "class Child(Row):\n"
        "    @property\n"
        "    def label(self) -> str:\n"
        "        return super().base_label()\n"
        "\n"
        "async def run(args, state):\n"
        "    row = Child(name='alpha', count=2)\n"
        "    rendered = Template('{{ row.label }}-{{ row.count }}').render(row=row)\n"
        "    score = fuzz.ratio('alpha', 'alfa')\n"
        "    return {'rendered': rendered, 'score': score, 'via_getattr': getattr(row, 'count')}\n"
    )
    body = await library_sdk.run("python", code, actor=sdk_actor, policy=sandbox_policy(30), timeout=60)
    assert body.status == "completed", body.error
    result = body.result
    assert isinstance(result, dict)
    assert result["rendered"] == "alpha-2"
    assert result["via_getattr"] == 2
    assert isinstance(result["score"], float)
    assert result["score"] > 0


@pytest.mark.asyncio
async def test_python_blocks_system_file_and_cpu_spin(library_sdk: SandboxSdk, sdk_actor: SandboxActor) -> None:
    blocked = await library_sdk.run(
        "python", "import io\n\nasync def run(args, state):\n    return io.FileIO('/etc/hosts').read()\n",
        actor=sdk_actor, policy=sandbox_policy(30), timeout=60,
    )
    assert blocked.status == "failed", blocked
    error = blocked.error
    assert error is not None
    assert "SandboxPolicyViolation" in error.exception_type or "Permission" in error.exception_type

    spun = await library_sdk.run(
        "python", "async def run(args, state):\n    while True:\n        pass\n",
        actor=sdk_actor, policy=sandbox_policy(15, cpu_seconds=1), timeout=30,
    )
    assert spun.status == "failed", spun
    spun_error = spun.error
    assert spun_error is not None
    assert spun_error.stage == "timeout"


@pytest.mark.asyncio
async def test_typescript_enum_libraries_and_string_process(library_sdk: SandboxSdk, sdk_actor: SandboxActor) -> None:
    code = """
import { z } from "zod";
enum Status { Ready = "ready" }
export async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const note = "process this fetch(url) payload";
  const parsed = z.object({ status: z.nativeEnum(Status) }).parse({ status: Status.Ready });
  return { note, parsed, env: variables.api_env ?? null };
}
"""
    body = await library_sdk.run(
        "typescript", code,
        actor=sdk_actor, state={"variables": {"api_env": "prod"}}, policy=sandbox_policy(30), timeout=60,
    )
    assert body.status == "completed", body.error
    result = body.result
    assert isinstance(result, dict)
    assert result["note"] == "process this fetch(url) payload"
    assert result["env"] == "prod"


@pytest.mark.asyncio
async def test_python_files_roundtrip_and_missing_delete(sdk: SandboxSdk, sdk_actor: SandboxActor) -> None:
    code = """
async def run(args, state):
    created = await files.create(content="alpha", original_name="note.txt", content_mode="raw")
    read_back = await files.get_bytes(file_id=created["file_id"])
    replaced = await files.replace(file_id=created["file_id"], content="beta", content_mode="raw")
    replaced_bytes = await files.get_bytes(file_id=replaced["file_id"])
    deleted = await files.delete(file_id=created["file_id"])
    missing = None
    try:
        missing = await files.get_bytes(file_id=created["file_id"])
    except Exception as exc:
        missing = str(exc)
    blocked = None
    try:
        blocked = await http.request(method="GET", url="http://169.254.169.254/latest/meta-data/")
    except Exception as exc:
        blocked = str(exc)
    return {
        "file_id": created["file_id"],
        "same_id": replaced["file_id"],
        "created": read_back["content_base64"],
        "replaced": replaced_bytes["content_base64"],
        "deleted": deleted["deleted"],
        "after_delete": missing,
        "ssrf_error": blocked,
    }
"""
    body = await sdk.run("python", code, actor=sdk_actor, policy=sandbox_policy(30), timeout=90)
    assert body.status == "completed", body.error
    result = body.result
    assert isinstance(result, dict)
    assert result["file_id"] == result["same_id"]
    assert base64.b64decode(str(result["created"])) == b"alpha"
    assert base64.b64decode(str(result["replaced"])) == b"beta"
    assert result["deleted"] is True
    assert "not found" in str(result["after_delete"]).lower() or "File not found" in str(result["after_delete"])
    assert "blocked" in str(result["ssrf_error"]).lower()
