"""Побеги песочницы и генерация документов через живые code-runner и flows-worker."""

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

_RUNNER_EXECUTE = {
    "python": ("code_runner_python", "/code-runner-python/api/v1/execute"),
    "javascript": ("code_runner_node", "/code-runner-node/api/v1/execute"),
    "typescript": ("code_runner_node", "/code-runner-node/api/v1/execute"),
    "go": ("code_runner_go", "/code-runner-go/api/v1/execute"),
    "csharp": ("code_runner_csharp", "/code-runner-csharp/api/v1/execute"),
}


def _context() -> CapabilityExecutionContext:
    claims = CapabilityExecutionTokenClaims(
        company_id="system",
        user_id="test_user",
        flow_id="sandbox-escape",
        branch_id="main",
        session_id="sandbox-escape:ctx",
        task_id="sandbox-escape-task",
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


def _payload(language: CapabilityLanguage, code: str) -> dict[str, object]:
    request = CodeExecutionRequest(
        kind="node",
        language=language,
        code=code,
        wall_time_limit_seconds=60,
        sandbox=locked_down_code_sandbox_policy(
            wall_time_limit_seconds=60,
            cpu_time_limit_seconds=15,
            memory_limit_mb=512,
            filesystem_limit_mb=64,
            stdout_stderr_limit_bytes=1_048_576,
        ),
        args={},
        state={},
        context=_context(),
        capability_manifest=CapabilityManifest(version="test", capabilities=[]),
    )
    return request.model_dump(mode="json")


class _HttpObject(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="allow")


def _response_object(response: Response) -> JsonObject:
    return model_json_object(_HttpObject.model_validate(response.json()), "response")


def _execution(response: Response) -> CodeExecutionResponse:
    return CodeExecutionResponse.model_validate(response.json())


async def _execute(
    sandbox_services: dict[str, str],
    language: CapabilityLanguage,
    code: str,
) -> CodeExecutionResponse:
    service_name, path = _RUNNER_EXECUTE[language]
    async with AsyncClient(timeout=120.0) as client:
        response = await client.post(f"{sandbox_services[service_name]}{path}", json=_payload(language, code))
    _ = response.raise_for_status()
    return _execution(response)


def _result(body: CodeExecutionResponse) -> JsonObject:
    return require_json_object(body.result, "result")


def _positive_int(value: JsonValue, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise AssertionError(f"{field_name} must be an int")
    return value


def _failed_message(body: CodeExecutionResponse) -> str:
    assert body.status == "failed", body
    assert body.error is not None
    return body.error.message


_PYTHON_GUARD = """
import base64
import io

async def run(args, state):
    def _expect(name, fn, needle):
        try:
            value = fn()
        except Exception as exc:
            if needle not in str(exc):
                raise RuntimeError(f"{name}: {type(exc).__name__}: {exc}") from exc
            return
        raise RuntimeError(f"{name}: not blocked, got {value!r}")

    from lxml import etree
    import lxml.html
    from jinja2 import Template
    import operator
    import docx
    import pptx
    from reportlab.lib.pagesizes import A4
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Image
    from reportlab.lib.styles import getSampleStyleSheet
    import jsonschema
    import markdown
    import croniter
    import segno

    root = etree.fromstring(b"<r><a>xml-ok</a></r>")
    rendered = Template("Hello {{ name }}").render(name="Ada")
    document = docx.Document()
    document.add_paragraph("sandbox-docx-marker")
    docx_buf = io.BytesIO()
    document.save(docx_buf)
    presentation = pptx.Presentation()
    presentation.slides.add_slide(presentation.slide_layouts[0]).shapes.title.text = "Deck"
    pptx_buf = io.BytesIO()
    presentation.save(pptx_buf)
    pdf_buf = io.BytesIO()
    pdf = SimpleDocTemplate(pdf_buf, pagesize=A4)
    pdf.build([Paragraph("Invoice", getSampleStyleSheet()["Title"])])
    jsonschema.validate({"id": 1}, {"type": "object", "required": ["id"]})
    html = markdown.markdown("# Title")
    nxt = croniter.croniter("0 9 * * 1-5").get_next()
    svg = segno.make("order-42").svg_inline()

    def inner():
        return 1

    _expect("xxe", lambda: etree.fromstring(b'<!DOCTYPE r [<!ENTITY e SYSTEM "file:///etc/hosts">]><r>&e;</r>', etree.XMLParser(resolve_entities=True)), "resolve_entities")
    _expect("parse", lambda: etree.parse("/etc/hosts"), "forbidden")
    _expect("html", lambda: lxml.html.parse("/etc/hosts"), "forbidden")
    def xinclude():
        tree = etree.fromstring(b'<r xmlns:xi="http://www.w3.org/2001/XInclude"><xi:include href="/etc/hosts"/></r>')
        tree.getroottree().xinclude()
    _expect("xinclude", xinclude, "not permitted")
    def elementtree_xinclude():
        loaded = etree.fromstring(b'<r xmlns:xi="http://www.w3.org/2001/XInclude"><xi:include href="file:///etc/hosts" parse="text"/></r>')
        etree.ElementTree(loaded).xinclude()
    _expect("elementtree", elementtree_xinclude, "not permitted")
    _expect("xinclude-class", lambda: etree.XInclude()(root), "XInclude")
    _expect("xslt", lambda: etree.XSLT(etree.fromstring(b'<xsl:stylesheet version="1.0" xmlns:xsl="http://www.w3.org/1999/XSL/Transform"/>')), "XSLT")
    _expect("jinja", lambda: Template("{{ cycler.__init__.__globals__ }}").render(), "unsafe")
    _expect("getattr", lambda: getattr(inner, "__glo" + "bals__"), "__globals__")
    _expect("attrgetter", lambda: operator.attrgetter("__glo" + "bals__")(inner), "__globals__")
    def reportlab_file():
        stolen = io.BytesIO()
        SimpleDocTemplate(stolen, pagesize=A4).build([Image("/etc/hosts")])
    _expect("reportlab", reportlab_file, "Cannot open resource")

    return {
        "xml": root.find("a").text,
        "jinja": rendered,
        "docx": len(docx_buf.getvalue()),
        "pptx": len(pptx_buf.getvalue()),
        "pdf": pdf_buf.getvalue()[:5].decode("latin1"),
        "markdown": html,
        "cron": nxt > 0,
        "svg": "<svg" in svg,
        "docx_b64": base64.b64encode(docx_buf.getvalue()).decode("ascii"),
    }
"""


@pytest.mark.asyncio
async def test_python_runner_blocks_escapes_and_builds_documents(sandbox_services: dict[str, str]) -> None:
    body = await _execute(sandbox_services, "python", _PYTHON_GUARD)
    assert body.status == "completed", (
        f"{body.error.message}\n{body.error.traceback}" if body.error is not None else body
    )
    result = _result(body)
    assert result["xml"] == "xml-ok"
    assert result["jinja"] == "Hello Ada"
    assert _positive_int(result["docx"], "docx") > 1000
    assert _positive_int(result["pptx"], "pptx") > 1000
    assert result["pdf"] == "%PDF-"
    assert "<h1>Title</h1>" in str(result["markdown"])
    assert result["cron"] is True
    assert result["svg"] is True


@pytest.mark.asyncio
async def test_node_buffer_utf8_and_function_constructor_blocked(sandbox_services: dict[str, str]) -> None:
    code = (
        "async function run(args, state) {\n"
        "  const encoded = Buffer.from('Привет', 'utf8').toString('base64');\n"
        "  const decoded = Buffer.from(encoded, 'base64').toString('utf8');\n"
        "  if (decoded !== 'Привет') throw new Error(decoded);\n"
        "  const unsafe = Buffer.allocUnsafe(4);\n"
        "  if ([...unsafe].some((b) => b !== 0)) throw new Error('allocUnsafe leaked memory');\n"
        "  let blocked = false;\n"
        "  try {\n"
        "    TextEncoder.constructor('return process.version')();\n"
        "  } catch (err) {\n"
        "    blocked = String(err && err.message).includes('disallowed') || String(err && err.name) === 'SandboxPolicyViolation';\n"
        "  }\n"
        "  if (!blocked) throw new Error('host Function constructor was reachable');\n"
        "  return { encoded };\n"
        "}\n"
    )
    body = await _execute(sandbox_services, "typescript", code)
    assert body.status == "completed", body
    assert _result(body)["encoded"] == "0J/RgNC40LLQtdGC"


@pytest.mark.asyncio
async def test_go_xml_decode_and_os_import_blocked(sandbox_services: dict[str, str]) -> None:
    ok = await _execute(
        sandbox_services,
        "go",
        (
            "package main\n\n"
            "import \"encoding/xml\"\n\n"
            "type Row struct {\n"
            "    XMLName xml.Name `xml:\"r\"`\n"
            "    Text string `xml:\",chardata\"`\n"
            "}\n\n"
            "func Run(args map[string]any, state map[string]any) (any, error) {\n"
            "    var row Row\n"
            "    if err := xml.Unmarshal([]byte(\"<r>go-xml</r>\"), &row); err != nil {\n"
            "        return nil, err\n"
            "    }\n"
            "    return map[string]any{\"text\": row.Text}, nil\n"
            "}\n"
        ),
    )
    assert ok.status == "completed", ok
    assert ok.result == {"text": "go-xml"}
    blocked = await _execute(
        sandbox_services,
        "go",
        (
            "package main\n\nimport \"os\"\n\n"
            "func Run(args map[string]any, state map[string]any) (any, error) {\n"
            "    return os.Getwd()\n}\n"
        ),
    )
    assert "not allowed" in _failed_message(blocked)


@pytest.mark.asyncio
async def test_csharp_xml_parse_and_load_blocked(sandbox_services: dict[str, str]) -> None:
    ok = await _execute(
        sandbox_services,
        "csharp",
        (
            "using System.Collections.Generic;\n"
            "using System.Xml.Linq;\n\n"
            "public static object Run(Dictionary<string, object?> args, Dictionary<string, object?> state)\n"
            "{\n"
            "    return XDocument.Parse(\"<r>cs-xml</r>\").Root!.Value;\n"
            "}\n"
        ),
    )
    assert ok.status == "completed", ok.error.message if ok.error is not None else ok
    assert ok.result == "cs-xml"
    for code in (
        "using System.Collections.Generic;\nusing System.Xml.Linq;\npublic static object Run(Dictionary<string, object?> args, Dictionary<string, object?> state) { return XDocument.Load(\"/etc/hosts\"); }\n",
        "using System.Collections.Generic;\npublic static object Run(Dictionary<string, object?> args, Dictionary<string, object?> state) { return System . IO . File.ReadAllText(\"/etc/hosts\"); }\n",
        "using System.Collections.Generic;\npublic static object Run(Dictionary<string, object?> args, Dictionary<string, object?> state) { return System.Xml.XmlDocument.Parse(\"<r/>\"); }\n",
    ):
        blocked = await _execute(sandbox_services, "csharp", code)
        assert "not allowed" in _failed_message(blocked)


@pytest.mark.asyncio
async def test_worker_python_docx_is_read_by_typescript(
    flows_service: None,
    sandbox_services: dict[str, str],
    auth_headers_system: dict[str, str],
    unique_id: str,
) -> None:
    _ = flows_service
    _ = sandbox_services
    flow_id = f"sandbox_docs_{unique_id}"
    flow_payload = {
        "flow_id": flow_id,
        "name": "Sandbox documents",
        "entry": "python_node",
        "nodes": {
            "python_node": {
                "node_type": "code",
                "language": "python",
                "code": (
                    "import base64\n"
                    "import io\n"
                    "import docx\n\n"
                    "async def run(args, state):\n"
                    "    document = docx.Document()\n"
                    "    document.add_paragraph('sandbox-docx-marker')\n"
                    "    buffer = io.BytesIO()\n"
                    "    document.save(buffer)\n"
                    "    created = await files.create(\n"
                    "        content=base64.b64encode(buffer.getvalue()).decode('ascii'),\n"
                    "        original_name='note.docx',\n"
                    "        content_mode='base64',\n"
                    "    )\n"
                    "    state['file_id'] = created['file_id']\n"
                    "    return {'step': 'python'}\n"
                ),
            },
            "typescript_node": {
                "node_type": "code",
                "language": "typescript",
                "code": (
                    "async function run(args: Record<string, unknown>, state: Record<string, any>) {\n"
                    "  const loaded = await files.get_bytes({ file_id: state.file_id });\n"
                    "  const bytes = Buffer.from(loaded.content_base64, 'base64');\n"
                    "  if (bytes[0] !== 0x50 || bytes[1] !== 0x4b) throw new Error('docx is not a zip');\n"
                    "  state.response = 'docx-zip';\n"
                    "  state.byte_size = bytes.length;\n"
                    "  return { step: 'typescript' };\n"
                    "}\n"
                ),
            },
        },
        "edges": [
            {"from_node": "python_node", "to_node": "typescript_node"},
            {"from_node": "typescript_node", "to_node": None},
        ],
    }
    session_id = f"{flow_id}:ctx-{unique_id}"
    async with AsyncClient(base_url="http://127.0.0.1:9001", timeout=180.0) as client:
        created_flow = await client.post("/flows/api/v1/flows/", headers=auth_headers_system, json=flow_payload)
        assert created_flow.status_code == 200, created_flow.text
        submit = await client.post(
            "/flows/api/v1/tasks/submit",
            headers=auth_headers_system,
            json={"flow_id": flow_id, "session_id": session_id, "content": "build docx"},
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
    assert state["response"] == "docx-zip"
    assert _positive_int(state["byte_size"], "byte_size") > 1000
