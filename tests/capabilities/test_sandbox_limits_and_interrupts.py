"""Живые лимиты песочницы, паритет FlowInterrupt и unicode/binary roundtrip.

Без моков: настоящие runner-поды и capability-gateway. CPU-лимит обязан убивать
busy-loop, stdout-флуд не должен подвешивать runner, прерывание flow работает
на всех языках одинаково, а байты файла переживают roundtrip через языки.
"""

from __future__ import annotations

import base64

import pytest
from httpx2 import AsyncClient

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
from core.types import JsonObject, model_json_object, require_json_object
from tests.capabilities.capability_language_helpers import fetch_manifest

pytestmark = pytest.mark.timeout(300)


def _context(company_id: str = "system", user_id: str = "test_user") -> CapabilityExecutionContext:
    claims = CapabilityExecutionTokenClaims(
        company_id=company_id,
        user_id=user_id,
        flow_id="limits-flow",
        branch_id="main",
        session_id="limits:ctx",
        task_id="limits-task",
        context_id="ctx",
        channel="a2a",
        exp=execution_token_exp(300),
    )
    return CapabilityExecutionContext(
        execution_token=issue_execution_token(claims),
        company_id=company_id,
        user_id=user_id,
        flow_id=claims.flow_id,
        branch_id=claims.branch_id,
        session_id=claims.session_id,
        task_id=claims.task_id,
        context_id=claims.context_id,
        channel=claims.channel,
    )


def _payload(
    language: CapabilityLanguage,
    code: str,
    *,
    wall: int = 60,
    cpu: int = 15,
    stdout_bytes: int = 1_048_576,
    manifest: CapabilityManifest | None = None,
    args: JsonObject | None = None,
) -> dict[str, object]:
    request = CodeExecutionRequest(
        kind="node",
        language=language,
        code=code,
        wall_time_limit_seconds=wall,
        sandbox=locked_down_code_sandbox_policy(
            wall_time_limit_seconds=wall,
            cpu_time_limit_seconds=cpu,
            memory_limit_mb=512,
            filesystem_limit_mb=64,
            stdout_stderr_limit_bytes=stdout_bytes,
        ),
        args=args or {},
        state={},
        context=_context(),
        capability_manifest=manifest or CapabilityManifest(version="test", capabilities=[]),
    )
    return request.model_dump(mode="json")


_RUNNER_EXECUTE: dict[CapabilityLanguage, tuple[str, str]] = {
    "python": ("code_runner_python", "/code-runner-python/api/v1/execute"),
    "javascript": ("code_runner_node", "/code-runner-node/api/v1/execute"),
    "typescript": ("code_runner_node", "/code-runner-node/api/v1/execute"),
    "go": ("code_runner_go", "/code-runner-go/api/v1/execute"),
    "csharp": ("code_runner_csharp", "/code-runner-csharp/api/v1/execute"),
}


async def _execute(
    sandbox_services: dict[str, str],
    language: CapabilityLanguage,
    payload: dict[str, object],
) -> CodeExecutionResponse:
    service_name, path = _RUNNER_EXECUTE[language]
    async with AsyncClient(timeout=180.0) as client:
        response = await client.post(f"{sandbox_services[service_name]}{path}", json=payload)
    _ = response.raise_for_status()
    return CodeExecutionResponse.model_validate(response.json())


@pytest.mark.asyncio
async def test_python_cpu_limit_kills_busy_loop(sandbox_services: dict[str, str]) -> None:
    code = "async def run(args, state):\n    while True:\n        pass\n"
    body = await _execute(sandbox_services, "python", _payload("python", code, wall=30, cpu=2))
    assert body.status == "failed", body
    assert body.error is not None
    assert "cpu" in body.error.message.lower() or "timeout" in (body.error.stage or "").lower(), (
        body.error.message
    )


@pytest.mark.asyncio
async def test_typescript_busy_loop_does_not_hang_runner(sandbox_services: dict[str, str]) -> None:
    code = "async function run(args, state) {\n  while (true) {}\n  return 1;\n}\n"
    body = await _execute(sandbox_services, "typescript", _payload("typescript", code, wall=12, cpu=2))
    assert body.status == "failed", f"busy loop must not complete: {body.status}"
    probe = await _execute(
        sandbox_services,
        "typescript",
        _payload("typescript", "async function run(args, state) {\n  return 'alive';\n}\n"),
    )
    assert probe.status == "completed", "runner must stay healthy after a killed busy loop"
    assert probe.result == "alive"


@pytest.mark.asyncio
async def test_python_stdout_flood_stays_within_limit(sandbox_services: dict[str, str]) -> None:
    code = (
        "async def run(args, state):\n"
        "    for index in range(20000):\n"
        "        print('x' * 200)\n"
        "    return 'done'\n"
    )
    body = await _execute(
        sandbox_services, "python", _payload("python", code, wall=60, cpu=30, stdout_bytes=65_536)
    )
    assert body.status in ("completed", "failed"), f"unexpected status: {body.status}"
    probe = await _execute(
        sandbox_services,
        "python",
        _payload("python", "async def run(args, state):\n    return 'alive'\n"),
    )
    assert probe.status == "completed", "runner must stay healthy after a stdout flood"
    assert probe.result == "alive"


@pytest.mark.asyncio
async def test_javascript_flow_interrupt(sandbox_services: dict[str, str]) -> None:
    code = (
        "async function run(args, state) {\n"
        "  throw new FlowInterrupt('Need a name');\n"
        "}\n"
    )
    body = await _execute(sandbox_services, "javascript", _payload("javascript", code))
    assert body.status == "interrupted", body
    assert body.interrupt is not None
    interrupt = model_json_object(body.interrupt, "interrupt")
    assert interrupt["kind"] == "user_message"
    body_payload = require_json_object(interrupt.get("body"), "interrupt.body")
    assert body_payload["question"] == "Need a name"


@pytest.mark.asyncio
async def test_go_flow_interrupt(sandbox_services: dict[str, str]) -> None:
    code = (
        "package main\n\n"
        "func Run(args map[string]any, state map[string]any) (any, error) {\n"
        "    return nil, Interrupt(\"Need a name\")\n"
        "}\n"
    )
    body = await _execute(sandbox_services, "go", _payload("go", code))
    assert body.status == "interrupted", body
    assert body.interrupt is not None
    interrupt = model_json_object(body.interrupt, "interrupt")
    assert interrupt["kind"] == "user_message"
    body_payload = require_json_object(interrupt.get("body"), "interrupt.body")
    assert body_payload["question"] == "Need a name"


@pytest.mark.asyncio
async def test_csharp_flow_interrupt(sandbox_services: dict[str, str]) -> None:
    code = (
        "using System.Collections.Generic;\n"
        "using System.Threading.Tasks;\n\n"
        "Task<object?> Run(Dictionary<string, object?> args, Dictionary<string, object?> state)\n"
        "{\n"
        "    throw new FlowInterrupt(\"Need a name\");\n"
        "}\n"
    )
    body = await _execute(sandbox_services, "csharp", _payload("csharp", code))
    assert body.status == "interrupted", body
    assert body.interrupt is not None
    interrupt = model_json_object(body.interrupt, "interrupt")
    assert interrupt["kind"] == "user_message"
    body_payload = require_json_object(interrupt.get("body"), "interrupt.body")
    assert body_payload["question"] == "Need a name"


_UNICODE_TEXT = "Привет, \u4e2d\u6587\u30c6\u30b9\u30c8 — эмодзи 🚀🤖 и æøå ünïcødé"


@pytest.mark.asyncio
async def test_unicode_text_file_roundtrip_across_languages(sandbox_services: dict[str, str]) -> None:
    manifest = CapabilityManifest.model_validate(await fetch_manifest(sandbox_services))
    python_code = (
        "async def run(args, state):\n"
        "    text = args['text']\n"
        "    created = await files.create(content=text, original_name='отчёт--🚀.txt', content_mode='raw')\n"
        "    loaded = await files.get_bytes(file_id=created['file_id'])\n"
        "    return {'file_id': created['file_id'], 'base64': loaded['content_base64']}\n"
    )
    created_body = await _execute(
        sandbox_services,
        "python",
        _payload("python", python_code, manifest=manifest, args={"text": _UNICODE_TEXT}),
    )
    assert created_body.status == "completed", created_body.error
    created = require_json_object(created_body.result, "created")
    file_id = created["file_id"]
    expected_b64 = base64.b64encode(_UNICODE_TEXT.encode("utf-8")).decode("ascii")
    assert created["base64"] == expected_b64, "python read-back bytes diverged"

    ts_code = (
        "async function run(args, state) {\n"
        "  const loaded = await files.get_bytes({ file_id: args.file_id });\n"
        "  return { base64: loaded.content_base64 };\n"
        "}\n"
    )
    ts_body = await _execute(
        sandbox_services,
        "typescript",
        _payload("typescript", ts_code, manifest=manifest, args={"file_id": file_id}),
    )
    assert ts_body.status == "completed", ts_body.error
    ts_result = require_json_object(ts_body.result, "ts")
    assert ts_result["base64"] == expected_b64, "typescript read bytes diverged"


@pytest.mark.asyncio
async def test_binary_file_roundtrip_preserves_every_byte(sandbox_services: dict[str, str]) -> None:
    manifest = CapabilityManifest.model_validate(await fetch_manifest(sandbox_services))
    binary = bytes(range(256)) * 4
    binary_b64 = base64.b64encode(binary).decode("ascii")
    python_code = (
        "async def run(args, state):\n"
        "    created = await files.create(content=args['b64'], original_name='bytes.bin', content_mode='base64')\n"
        "    return {'file_id': created['file_id']}\n"
    )
    created_body = await _execute(
        sandbox_services,
        "python",
        _payload("python", python_code, manifest=manifest, args={"b64": binary_b64}),
    )
    assert created_body.status == "completed", created_body.error
    file_id = require_json_object(created_body.result, "created")["file_id"]

    go_code = (
        "package main\n\n"
        "import \"fmt\"\n\n"
        "func Run(args map[string]any, state map[string]any) (any, error) {\n"
        "    payload, err := files.GetBytes(map[string]any{\"file_id\": args[\"file_id\"]})\n"
        "    if err != nil {\n"
        "        return nil, err\n"
        "    }\n"
        "    body, ok := payload.(map[string]any)\n"
        "    if !ok {\n"
        "        return nil, fmt.Errorf(\"files.get_bytes returned %T\", payload)\n"
        "    }\n"
        "    return map[string]any{\"base64\": body[\"content_base64\"]}, nil\n"
        "}\n"
    )
    go_body = await _execute(
        sandbox_services,
        "go",
        _payload("go", go_code, manifest=manifest, args={"file_id": file_id}),
    )
    assert go_body.status == "completed", go_body.error
    go_result = require_json_object(go_body.result, "go")
    assert go_result["base64"] == binary_b64, "binary bytes diverged after go read"

_DOCUMENT_LIBS_CODE = r"""
async def run(args, state):
    import io
    import jsonschema
    import markdown
    import rapidfuzz
    from croniter import croniter
    from jinja2.sandbox import SandboxedEnvironment
    import segno

    out = {}

    jsonschema.validate({"sku": "a", "qty": 2}, {"type": "object", "required": ["sku"]})
    out["jsonschema"] = True

    html = markdown.markdown("# Title\n\n**bold**")
    out["markdown"] = "<h1>" in html and "<strong>" in html

    out["rapidfuzz"] = rapidfuzz.fuzz.ratio("kitten", "sitting") > 40

    cron = croniter("0 9 * * 1-5", None)
    out["croniter"] = cron.get_next() is not None

    env = SandboxedEnvironment()
    out["jinja2"] = env.from_string("Hello {{ name }}!").render(name="Lara") == "Hello Lara!"

    buffer = io.BytesIO()
    segno.make("https://platform.example").save(buffer, kind="png")
    png = buffer.getvalue()
    out["segno"] = len(png) > 100 and png[:4] == b"\x89PNG"

    from PIL import Image
    image = Image.new("RGB", (8, 8), (255, 0, 0))
    img_buffer = io.BytesIO()
    image.save(img_buffer, format="PNG")
    reopened = Image.open(io.BytesIO(img_buffer.getvalue()))
    out["pil"] = reopened.size == (8, 8) and reopened.getpixel((0, 0))[:3] == (255, 0, 0)

    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas as pdf_canvas
    pdf_buffer = io.BytesIO()
    pdf = pdf_canvas.Canvas(pdf_buffer, pagesize=A4)
    pdf.drawString(72, 800, "Platform PDF")
    pdf.save()
    pdf_bytes = pdf_buffer.getvalue()
    out["reportlab"] = pdf_bytes[:5] == b"%PDF-" and len(pdf_bytes) > 500

    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(pdf_bytes))
    out["pypdf"] = len(reader.pages) == 1 and "Platform PDF" in (reader.pages[0].extract_text() or "")

    from lxml import etree
    root = etree.fromstring(b"<order><sku>a</sku></order>")
    out["lxml"] = root.findtext("sku") == "a"

    from pptx import Presentation
    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[5])
    slide.shapes.title.text = "Q4"
    pptx_buffer = io.BytesIO()
    presentation.save(pptx_buffer)
    out["pptx"] = len(pptx_buffer.getvalue()) > 1000

    return out
"""


@pytest.mark.asyncio
async def test_python_document_and_media_libraries_execute(sandbox_services: dict[str, str]) -> None:
    body = await _execute(
        sandbox_services,
        "python",
        _payload("python", _DOCUMENT_LIBS_CODE, wall=90, cpu=30),
    )
    assert body.status == "completed", body.error
    result = require_json_object(body.result, "libraries")
    expected = [
        "jsonschema", "markdown", "rapidfuzz", "croniter", "jinja2",
        "segno", "pil", "reportlab", "pypdf", "lxml", "pptx",
    ]
    missing = [name for name in expected if result.get(name) is not True]
    assert not missing, f"libraries failed: {missing}; result={result}"


_ATTR_RELAXED_CODE = r"""
async def run(args, state):
    import io
    import re
    import zipfile

    rx = re.compile("ord(er)-(\\d+)")
    match = rx.search("order-42")
    if match is None or match.group(2) != "42":
        raise RuntimeError("re.compile broken")

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("hello.txt", "hi")
    buffer.seek(0)
    with zipfile.ZipFile(buffer) as archive:
        with archive.open("hello.txt") as entry:
            if entry.read() != b"hi":
                raise RuntimeError("zipfile open broken")

    from PIL import Image
    image = Image.new("RGB", (4, 4), (0, 255, 0))
    img_buffer = io.BytesIO()
    image.save(img_buffer, format="PNG")
    img_buffer.seek(0)
    reopened = Image.open(img_buffer)
    if reopened.size != (4, 4):
        raise RuntimeError("Image.open broken")

    return {"re": True, "zipfile": True, "pil_open": True}
"""


@pytest.mark.asyncio
async def test_python_library_open_compile_attributes_execute(sandbox_services: dict[str, str]) -> None:
    body = await _execute(sandbox_services, "python", _payload("python", _ATTR_RELAXED_CODE))
    assert body.status == "completed", body.error
    result = require_json_object(body.result, "attrs")
    assert result == {"re": True, "zipfile": True, "pil_open": True}


@pytest.mark.asyncio
async def test_python_builtin_open_stays_blocked(sandbox_services: dict[str, str]) -> None:
    code = "async def run(args, state):\n    handle = open('/etc/passwd')\n    return handle.read()\n"
    body = await _execute(sandbox_services, "python", _payload("python", code))
    assert body.status == "failed", body
    assert body.error is not None
    assert "open" in body.error.message


@pytest.mark.asyncio
async def test_python_io_open_outside_workspace_stays_blocked(sandbox_services: dict[str, str]) -> None:
    code = (
        "import io\n\n"
        "async def run(args, state):\n"
        "    handle = io.open('/etc/passwd')\n"
        "    return handle.read()\n"
    )
    body = await _execute(sandbox_services, "python", _payload("python", code))
    assert body.status == "failed", f"io.open escape must fail: {body.status}"
    assert body.error is not None
