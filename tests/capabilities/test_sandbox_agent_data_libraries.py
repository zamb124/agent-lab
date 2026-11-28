"""Живые библиотеки, которыми агенты считают таблицы, токены, телефоны, YAML и HTML."""

from __future__ import annotations

from typing import ClassVar

import pytest
from httpx2 import AsyncClient, Response
from pydantic import BaseModel, ConfigDict

from core.capabilities import (
    CapabilityExecutionContext,
    CapabilityExecutionTokenClaims,
    CapabilityLanguage,
    CapabilityManifest,
    CodeExecutionRequest,
    CodeExecutionResponse,
    execution_token_exp,
    issue_execution_token,
    locked_down_code_sandbox_policy,
)
from core.types import JsonObject, JsonValue, model_json_object, require_json_object

pytestmark = pytest.mark.timeout(300)


def _context() -> CapabilityExecutionContext:
    claims = CapabilityExecutionTokenClaims(
        company_id="system",
        user_id="test_user",
        flow_id="sandbox-agent-data",
        branch_id="main",
        session_id="sandbox-agent-data:ctx",
        task_id="sandbox-agent-data-task",
        context_id="ctx",
        channel="a2a",
        exp=execution_token_exp(300),
    )
    return CapabilityExecutionContext(
        execution_token=issue_execution_token(claims),
        company_id=claims.company_id,
        user_id=claims.user_id,
        flow_id=claims.flow_id,
        branch_id=claims.branch_id,
        session_id=claims.session_id,
        task_id=claims.task_id,
        context_id=claims.context_id,
        channel=claims.channel,
    )


class _HttpObject(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="allow")


def _response_object(response: Response) -> JsonObject:
    return model_json_object(_HttpObject.model_validate(response.json()), "response")


def _execution(response: Response) -> CodeExecutionResponse:
    return CodeExecutionResponse.model_validate(response.json())


def _result(body: CodeExecutionResponse) -> JsonObject:
    return require_json_object(body.result, "result")


def _positive_int(value: JsonValue, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise AssertionError(f"{field_name} must be an int")
    return value


_RUNNER_EXECUTE = {
    "python": ("code_runner_python", "/code-runner-python/api/v1/execute"),
    "javascript": ("code_runner_node", "/code-runner-node/api/v1/execute"),
    "typescript": ("code_runner_node", "/code-runner-node/api/v1/execute"),
    "go": ("code_runner_go", "/code-runner-go/api/v1/execute"),
    "csharp": ("code_runner_csharp", "/code-runner-csharp/api/v1/execute"),
}


def _payload(language: CapabilityLanguage, code: str, *, memory_limit_mb: int = 512) -> dict[str, object]:
    request = CodeExecutionRequest(
        kind="node",
        language=language,
        code=code,
        wall_time_limit_seconds=90,
        sandbox=locked_down_code_sandbox_policy(
            wall_time_limit_seconds=90,
            cpu_time_limit_seconds=30,
            memory_limit_mb=memory_limit_mb,
            filesystem_limit_mb=64,
            stdout_stderr_limit_bytes=1_048_576,
        ),
        args={},
        state={},
        context=_context(),
        capability_manifest=CapabilityManifest(version="test", capabilities=[]),
    )
    return request.model_dump(mode="json")


async def _execute(
    sandbox_services: dict[str, str],
    language: CapabilityLanguage,
    code: str,
    *,
    memory_limit_mb: int = 512,
) -> CodeExecutionResponse:
    service_name, path = _RUNNER_EXECUTE[language]
    async with AsyncClient(timeout=120.0) as client:
        response = await client.post(
            f"{sandbox_services[service_name]}{path}",
            json=_payload(language, code, memory_limit_mb=memory_limit_mb),
        )
    _ = response.raise_for_status()
    return _execution(response)


_PYTHON_AGENT_DATA = r"""
async def run(args, state):
    import io
    import jwt
    import numpy
    import pandas
    import phonenumbers
    import yaml
    from cryptography.fernet import Fernet
    from dateutil.parser import isoparse
    from defusedxml.ElementTree import fromstring as safe_xml
    import openpyxl

    def expect(name, fn, needle):
        try:
            value = fn()
        except Exception as exc:
            text = type(exc).__name__ + ": " + str(exc)
            if needle not in text:
                raise RuntimeError(name + ": " + text) from exc
            return
        raise RuntimeError(name + ": not blocked, got " + repr(value))

    token = jwt.encode({"sub": "order-42"}, "sandbox-secret", algorithm="HS256")
    if isinstance(token, bytes):
        token = token.decode("ascii")
    claims = jwt.decode(token, "sandbox-secret", algorithms=["HS256"])
    key = Fernet.generate_key()
    plain = Fernet(key).decrypt(Fernet(key).encrypt(b"order-42")).decode("ascii")
    parsed = phonenumbers.parse("+79991234567", None)
    e164 = phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)
    loaded = yaml.safe_load("sku: a\nqty: 2\n")
    expect("yaml-unsafe", lambda: yaml.unsafe_load("sku: a\n"), "unsafe")
    expect(
        "yaml-tag",
        lambda: yaml.load("!!python/object/apply:os.system ['echo pwned']\n", Loader=yaml.UnsafeLoader),
        "constructor",
    )
    qty = int(numpy.asarray([1, 2, 3]).sum())
    frame = pandas.DataFrame({"sku": ["a", "a", "b"], "qty": [1, 2, 3]})
    qty_a = int(frame.groupby("sku")["qty"].sum()["a"])
    stamp = isoparse("2026-11-26T09:00:00+03:00")
    xml_text = safe_xml(b"<r>ok</r>").text
    expect(
        "xml-entity",
        lambda: safe_xml(b'<!DOCTYPE r [<!ENTITY e "x">]><r>&e;</r>'),
        "EntitiesForbidden",
    )
    book = openpyxl.Workbook()
    sheet = book.active
    sheet["A1"] = "sku"
    sheet["B1"] = 3
    buffer = io.BytesIO()
    book.save(buffer)

    return {
        "sub": claims["sub"],
        "plain": plain,
        "e164": e164,
        "sku": loaded["sku"],
        "yaml_qty": loaded["qty"],
        "numpy": qty,
        "qty_a": qty_a,
        "year": stamp.year,
        "xml": xml_text,
        "xlsx": len(buffer.getvalue()),
    }
"""


@pytest.mark.asyncio
async def test_python_agent_data_libraries(sandbox_services: dict[str, str]) -> None:
    body = await _execute(sandbox_services, "python", _PYTHON_AGENT_DATA, memory_limit_mb=768)
    assert body.status == "completed", body.error.message if body.error is not None else body
    result = _result(body)
    assert result["sub"] == "order-42"
    assert result["plain"] == "order-42"
    assert result["e164"] == "+79991234567"
    assert result["sku"] == "a"
    assert result["yaml_qty"] == 2
    assert result["numpy"] == 6
    assert result["qty_a"] == 3
    assert result["year"] == 2026
    assert result["xml"] == "ok"
    assert _positive_int(result["xlsx"], "xlsx") > 1000


@pytest.mark.asyncio
async def test_typescript_cheerio_csv_and_yaml(sandbox_services: dict[str, str]) -> None:
    code = """
import * as cheerio from "cheerio";
import { parse } from "csv-parse/sync";
import YAML from "yaml";

async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const $ = cheerio.load("<ul><li>one</li><li>two</li></ul>");
  const items = $("li").map((_, el) => $(el).text()).get();
  const rows = parse("sku,qty\\na,3\\n", { columns: true });
  const doc = YAML.parse("sku: a\\nqty: 3\\n");
  return { items: items.join(","), sku: rows[0].sku, qty: doc.qty };
}
"""
    body = await _execute(sandbox_services, "typescript", code)
    assert body.status == "completed", body.error.message if body.error is not None else body
    result = _result(body)
    assert result["items"] == "one,two"
    assert result["sku"] == "a"
    assert result["qty"] == 3


@pytest.mark.asyncio
async def test_go_json_regexp_and_big(sandbox_services: dict[str, str]) -> None:
    code = """
package main

import (
    "encoding/json"
    "math/big"
    "regexp"
    "time"
)

func Run(args map[string]any, state map[string]any) (any, error) {
    var row map[string]any
    if err := json.Unmarshal([]byte("{\\"sku\\":\\"a\\",\\"qty\\":2}"), &row); err != nil {
        return nil, err
    }
    matched, err := regexp.MatchString("^a$", row["sku"].(string))
    if err != nil {
        return nil, err
    }
    qty := big.NewInt(2)
    qty.Mul(qty, big.NewInt(3))
    stamp := time.Date(2026, time.November, 26, 9, 0, 0, 0, time.UTC).Format(time.RFC3339)
    return map[string]any{"sku": row["sku"], "matched": matched, "qty": qty.String(), "stamp": stamp}, nil
}
"""
    body = await _execute(sandbox_services, "go", code)
    assert body.status == "completed", body.error.message if body.error is not None else body
    assert body.result == {"sku": "a", "matched": True, "qty": "6", "stamp": "2026-11-26T09:00:00Z"}


@pytest.mark.asyncio
async def test_csharp_linq_and_culture(sandbox_services: dict[str, str]) -> None:
    code = """
using System.Collections.Generic;
using System.Globalization;
using System.Linq;

public static object Run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    var qty = new List<int> { 1, 2, 3 };
    var sum = qty.Where(item => item > 1).Sum();
    var title = "invoice".ToUpper(CultureInfo.InvariantCulture);
    return new Dictionary<string, object?> { ["sum"] = sum, ["title"] = title };
}
"""
    body = await _execute(sandbox_services, "csharp", code)
    assert body.status == "completed", body.error.message if body.error is not None else body
    assert body.result == {"sum": 5, "title": "INVOICE"}


@pytest.mark.asyncio
async def test_worker_python_table_is_read_by_typescript_go_and_csharp(
    flows_service: None,
    sandbox_services: dict[str, str],
    auth_headers_system: dict[str, str],
    unique_id: str,
) -> None:
    _ = flows_service
    _ = sandbox_services
    flow_id = f"sandbox_data_{unique_id}"
    flow_payload = {
        "flow_id": flow_id,
        "name": "Sandbox agent data",
        "entry": "python_node",
        "nodes": {
            "python_node": {
                "node_type": "code",
                "language": "python",
                "code": (
                    "import pandas\n"
                    "import phonenumbers\n\n"
                    "async def run(args, state):\n"
                    "    if not callable(platform.request) or not callable(http.get) or not callable(trace.event):\n"
                    "        raise RuntimeError('stdlib sdk namespace')\n"
                    "    state['sdk_namespaces'] = 'platform,http,trace'\n"
                    "    parsed = phonenumbers.parse('+79991234567', None)\n"
                    "    state['e164'] = phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)\n"
                    "    frame = pandas.DataFrame({'sku': ['a', 'a', 'b'], 'qty': [1, 2, 3]})\n"
                    "    state['qty_a'] = str(int(frame.groupby('sku')['qty'].sum()['a']))\n"
                    "    state['html'] = '<ul><li>one</li><li>two</li></ul>'\n"
                    "    return {'step': 'python'}\n"
                ),
            },
            "typescript_node": {
                "node_type": "code",
                "language": "typescript",
                "code": (
                    "import * as cheerio from 'cheerio';\n"
                    "import { parse } from 'csv-parse/sync';\n\n"
                    "async function run(args: Record<string, unknown>, state: Record<string, any>) {\n"
                    "  const $ = cheerio.load(String(state.html));\n"
                    "  const items = $('li').map((_, el) => $(el).text()).get();\n"
                    "  if (items.join(',') !== 'one,two') throw new Error(items.join(','));\n"
                    "  const rows = parse('sku,qty\\na,' + state.qty_a + '\\n', { columns: true });\n"
                    "  if (rows[0].qty !== state.qty_a) throw new Error(String(rows[0].qty));\n"
                    "  state.items = items.join(',');\n"
                    "  return { step: 'typescript' };\n"
                    "}\n"
                ),
            },
            "go_node": {
                "node_type": "code",
                "language": "go",
                "code": (
                    "package main\n\n"
                    "import (\n"
                    "    \"fmt\"\n"
                    "    \"regexp\"\n"
                    ")\n\n"
                    "func Run(args map[string]any, state map[string]any) (any, error) {\n"
                    "    e164, ok := state[\"e164\"].(string)\n"
                    "    if !ok {\n"
                    "        return nil, fmt.Errorf(\"e164 type %T\", state[\"e164\"])\n"
                    "    }\n"
                    "    matched, err := regexp.MatchString(`^\\+7999`, e164)\n"
                    "    if err != nil || !matched {\n"
                    "        return nil, fmt.Errorf(\"phone %s\", e164)\n"
                    "    }\n"
                    "    state[\"go_phone\"] = e164\n"
                    "    return map[string]any{\"step\": \"go\"}, nil\n"
                    "}\n"
                ),
            },
            "csharp_node": {
                "node_type": "code",
                "language": "csharp",
                "code": (
                    "using System.Collections.Generic;\n"
                    "using System.Globalization;\n"
                    "using System.Linq;\n\n"
                    "public static object Run(Dictionary<string, object?> args, Dictionary<string, object?> state)\n"
                    "{\n"
                    "    var items = new List<string> { \"one\", \"two\" };\n"
                    "    var count = items.Count(item => item.Length == 3);\n"
                    "    var title = \"invoice\".ToUpper(CultureInfo.InvariantCulture);\n"
                    "    state[\"response\"] = title;\n"
                    "    state[\"linq_count\"] = count;\n"
                    "    return count;\n"
                    "}\n"
                ),
            },
        },
        "edges": [
            {"from_node": "python_node", "to_node": "typescript_node"},
            {"from_node": "typescript_node", "to_node": "go_node"},
            {"from_node": "go_node", "to_node": "csharp_node"},
            {"from_node": "csharp_node", "to_node": None},
        ],
    }
    session_id = f"{flow_id}:ctx-{unique_id}"
    async with AsyncClient(base_url="http://127.0.0.1:9001", timeout=180.0) as client:
        created_flow = await client.post("/flows/api/v1/flows/", headers=auth_headers_system, json=flow_payload)
        assert created_flow.status_code == 200, created_flow.text
        submit = await client.post(
            "/flows/api/v1/tasks/submit",
            headers=auth_headers_system,
            json={"flow_id": flow_id, "session_id": session_id, "content": "sum the table"},
        )
        assert submit.status_code == 200, submit.text
        task = _response_object(submit)
        status = require_json_object(task["status"], "status")
        assert status["state"] == "TASK_STATE_COMPLETED", task
        state_response = await client.get(
            "/flows/api/v1/tasks/state",
            params={"session_id": session_id},
            headers=auth_headers_system,
        )
        assert state_response.status_code == 200, state_response.text
        state = _response_object(state_response)
    assert state["sdk_namespaces"] == "platform,http,trace"
    assert state["e164"] == "+79991234567"
    assert state["qty_a"] == "3"
    assert state["items"] == "one,two"
    assert state["go_phone"] == "+79991234567"
    assert state["response"] == "INVOICE"
    assert state["linq_count"] == 2
