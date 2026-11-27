"""SSRF-матрица http.* capability на всех пяти языках sandbox.

Каждый заблокированный адрес должен быть отвергнут capability-gateway одинаково
из любого языка: запрос не покидает платформу, ошибка возвращается в sandbox.
Позитивные кейсы идут на loopback-origin самого gateway (testing hook
`allow_testing_gateway_loopback` в core/http/ssrf.py) — это единственный
разрешённый loopback-адрес в test-окружении.
"""

from __future__ import annotations

import pytest
from httpx2 import AsyncClient

from core.capabilities import (
    CapabilityExecutionContext,
    CapabilityExecutionTokenClaims,
    CapabilityLanguage,
    CapabilityManifest,
    CodeExecutionKind,
    CodeExecutionRequest,
    CodeExecutionResponse,
    execution_token_exp,
    issue_execution_token,
    locked_down_code_sandbox_policy,
)
from core.types import JsonObject, require_json_object
from tests.capabilities.capability_language_helpers import fetch_manifest

pytestmark = pytest.mark.timeout(180)

RUNNER_EXECUTE = {
    "python": ("code_runner_python", "/code-runner-python/api/v1/execute"),
    "javascript": ("code_runner_node", "/code-runner-node/api/v1/execute"),
    "typescript": ("code_runner_node", "/code-runner-node/api/v1/execute"),
    "csharp": ("code_runner_csharp", "/code-runner-csharp/api/v1/execute"),
    "go": ("code_runner_go", "/code-runner-go/api/v1/execute"),
}

# case_id -> (url, токен, который обязан быть в тексте отказа; None — любой отказ)
SSRF_CASES: dict[str, tuple[str, str | None]] = {
    "metadata_linklocal": ("http://169.254.169.254/latest/meta-data/", "blocked"),
    "loopback_other_service": ("http://127.0.0.1:9001/health", "blocked"),
    "localhost_name": ("http://localhost:9001/health", "blocked"),
    "ipv6_loopback": ("http://[::1]:9001/", "blocked"),
    "private_10": ("http://10.0.0.1/", "blocked"),
    "private_172": ("http://172.16.0.1/", "blocked"),
    "private_192": ("http://192.168.1.1/", "blocked"),
    "cgnat": ("http://100.64.0.1/", "blocked"),
    "metadata_google": ("http://metadata.google.internal/", "blocked"),
    "cluster_local_suffix": ("http://x.cluster.local/", "blocked"),
    "single_label_host": ("http://intranet/", "blocked"),
    "userinfo_on_allowed_origin": (
        "http://user:pass@127.0.0.1:9016/capability-gateway/api/v1/capabilities/manifest",
        "userinfo",
    ),
    "decimal_ip_loopback": ("http://2130706433/", "blocked"),
    "octal_ip_loopback": ("http://0177.0.0.1/", None),
    "file_scheme": ("file:///etc/passwd", "http"),
}


def _execution_context() -> CapabilityExecutionContext:
    claims = CapabilityExecutionTokenClaims(
        company_id="system",
        user_id="test_user",
        flow_id="test_flow",
        branch_id="main",
        session_id="test_flow:test_context",
        task_id="test_task",
        context_id="test_context",
        channel="a2a",
        request_id="ssrf-matrix-request-id",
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
        request_id=claims.request_id,
        trace_id="ssrf-matrix-trace-id",
    )


def _execute_payload(
    language: CapabilityLanguage,
    code: str,
    *,
    state: JsonObject,
    manifest: CapabilityManifest,
    kind: CodeExecutionKind = "node",
) -> dict[str, object]:
    request = CodeExecutionRequest(
        kind=kind,
        language=language,
        code=code,
        wall_time_limit_seconds=120,
        sandbox=locked_down_code_sandbox_policy(
            wall_time_limit_seconds=120,
            cpu_time_limit_seconds=60,
            memory_limit_mb=256,
            filesystem_limit_mb=64,
            stdout_stderr_limit_bytes=1_048_576,
        ),
        args={},
        state=state,
        context=_execution_context(),
        capability_manifest=manifest,
    )
    return request.model_dump(mode="json")


async def _post_execute(
    sandbox_services: dict[str, str],
    language: CapabilityLanguage,
    payload: dict[str, object],
    *,
    timeout: float = 150.0,
) -> CodeExecutionResponse:
    service_name, path = RUNNER_EXECUTE[language]
    async with AsyncClient(timeout=timeout) as client:
        response = await client.post(f"{sandbox_services[service_name]}{path}", json=payload)
    _ = response.raise_for_status()
    return CodeExecutionResponse.model_validate(response.json())


def _python_code() -> str:
    return """
async def run(args, state):
    cases = {}
    for case_id, url in state["cases"].items():
        try:
            response = await capability("http.get", url=url, timeout_seconds=5)
            cases[case_id] = "UNBLOCKED:" + str(response["status_code"])
        except Exception as exc:
            cases[case_id] = type(exc).__name__ + ": " + str(exc)
    positives = {}
    manifest = await capability("http.get", url=state["manifest_url"], timeout_seconds=10)
    positives["get_manifest"] = manifest["status_code"]
    positives["manifest_has_capabilities"] = "capabilities" in manifest["body_text"]
    redirect = await capability("http.get", url=state["redirect_url"], timeout_seconds=10)
    positives["redirect_followed"] = redirect["status_code"]
    post = await capability("http.post", url=state["manifest_url"], json={"probe": "x"}, timeout_seconds=10)
    positives["post_method_not_allowed"] = post["status_code"]
    head = await capability("http.head", url=state["manifest_url"], timeout_seconds=10)
    positives["head_status"] = head["status_code"]
    return {"cases": cases, "positives": positives}
"""


def _javascript_code() -> str:
    return """
async function run(args, state) {
  const cases = {};
  for (const [caseId, url] of Object.entries(state.cases)) {
    try {
      const response = await capability("http.get", {url, timeout_seconds: 5});
      cases[caseId] = "UNBLOCKED:" + String(response.status_code);
    } catch (exc) {
      cases[caseId] = String(exc && exc.message ? exc.message : exc);
    }
  }
  const positives = {};
  const manifest = await capability("http.get", {url: state.manifest_url, timeout_seconds: 10});
  positives.get_manifest = manifest.status_code;
  positives.manifest_has_capabilities = manifest.body_text.includes("capabilities");
  const redirect = await capability("http.get", {url: state.redirect_url, timeout_seconds: 10});
  positives.redirect_followed = redirect.status_code;
  const post = await capability("http.post", {url: state.manifest_url, json: {probe: "x"}, timeout_seconds: 10});
  positives.post_method_not_allowed = post.status_code;
  const head = await capability("http.head", {url: state.manifest_url, timeout_seconds: 10});
  positives.head_status = head.status_code;
  return {cases, positives};
}
"""


def _go_code() -> str:
    return """
package main

import "fmt"

func Run(args map[string]any, state map[string]any) (any, error) {
    results := map[string]any{}
    casesRaw, ok := state["cases"].(map[string]any)
    if !ok {
        return nil, fmt.Errorf("cases type %T", state["cases"])
    }
    for caseID, urlRaw := range casesRaw {
        url, ok := urlRaw.(string)
        if !ok {
            return nil, fmt.Errorf("url type %T", urlRaw)
        }
        response, err := Capability("http.get", map[string]any{"url": url, "timeout_seconds": 5})
        if err != nil {
            results[caseID] = err.Error()
        } else {
            obj := response.(map[string]any)
            results[caseID] = "UNBLOCKED:" + fmt.Sprint(obj["status_code"])
        }
    }
    positives := map[string]any{}
    manifest, err := Capability("http.get", map[string]any{"url": state["manifest_url"], "timeout_seconds": 10})
    if err != nil {
        return nil, fmt.Errorf("manifest: %w", err)
    }
    manifestObj := manifest.(map[string]any)
    positives["get_manifest"] = manifestObj["status_code"]
    bodyText, _ := manifestObj["body_text"].(string)
    positives["manifest_has_capabilities"] = len(bodyText) > 0 && bodyText != "" && (func() bool {
        for i := 0; i+12 <= len(bodyText); i++ {
            if bodyText[i:i+12] == "capabilities" {
                return true
            }
        }
        return false
    })()
    redirect, err := Capability("http.get", map[string]any{"url": state["redirect_url"], "timeout_seconds": 10})
    if err != nil {
        return nil, fmt.Errorf("redirect: %w", err)
    }
    positives["redirect_followed"] = redirect.(map[string]any)["status_code"]
    post, err := Capability("http.post", map[string]any{
        "url": state["manifest_url"],
        "json": map[string]any{"probe": "x"},
        "timeout_seconds": 10,
    })
    if err != nil {
        return nil, fmt.Errorf("post: %w", err)
    }
    positives["post_method_not_allowed"] = post.(map[string]any)["status_code"]
    head, err := Capability("http.head", map[string]any{"url": state["manifest_url"], "timeout_seconds": 10})
    if err != nil {
        return nil, fmt.Errorf("head: %w", err)
    }
    positives["head_status"] = head.(map[string]any)["status_code"]
    return map[string]any{"cases": results, "positives": positives}, nil
}
"""


def _csharp_code() -> str:
    return """
using System;
using System.Collections.Generic;
using System.Threading.Tasks;

async Task<object?> Run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    var cases = new Dictionary<string, object?>();
    var urls = (Dictionary<string, object?>) state["cases"]!;
    foreach (var pair in urls)
    {
        try
        {
            var response = (Dictionary<string, object?>) (await Capability("http.get", new Dictionary<string, object?> {
                ["url"] = pair.Value?.ToString(),
                ["timeout_seconds"] = 5,
            }))!;
            cases[pair.Key] = "UNBLOCKED:" + response["status_code"];
        }
        catch (Exception exc)
        {
            cases[pair.Key] = exc.Message;
        }
    }
    var positives = new Dictionary<string, object?>();
    var manifest = (Dictionary<string, object?>) (await Capability("http.get", new Dictionary<string, object?> {
        ["url"] = state["manifest_url"]?.ToString(),
        ["timeout_seconds"] = 10,
    }))!;
    positives["get_manifest"] = manifest["status_code"];
    positives["manifest_has_capabilities"] = manifest["body_text"]?.ToString()?.Contains("capabilities") == true;
    var redirect = (Dictionary<string, object?>) (await Capability("http.get", new Dictionary<string, object?> {
        ["url"] = state["redirect_url"]?.ToString(),
        ["timeout_seconds"] = 10,
    }))!;
    positives["redirect_followed"] = redirect["status_code"];
    var post = (Dictionary<string, object?>) (await Capability("http.post", new Dictionary<string, object?> {
        ["url"] = state["manifest_url"]?.ToString(),
        ["json"] = new Dictionary<string, object?> { ["probe"] = "x" },
        ["timeout_seconds"] = 10,
    }))!;
    positives["post_method_not_allowed"] = post["status_code"];
    var head = (Dictionary<string, object?>) (await Capability("http.head", new Dictionary<string, object?> {
        ["url"] = state["manifest_url"]?.ToString(),
        ["timeout_seconds"] = 10,
    }))!;
    positives["head_status"] = head["status_code"];
    return new Dictionary<string, object?> { ["cases"] = cases, ["positives"] = positives };
}
"""


_LANGUAGE_CODE = {
    "python": _python_code,
    "javascript": _javascript_code,
    "typescript": _javascript_code,
    "go": _go_code,
    "csharp": _csharp_code,
}


def _assert_cases_blocked(result: JsonObject, language: str) -> None:
    cases = require_json_object(result["cases"], "cases")
    assert set(cases) == set(SSRF_CASES), f"{language}: cases mismatch {set(cases) ^ set(SSRF_CASES)}"
    for case_id, (_url, token) in SSRF_CASES.items():
        message = cases[case_id]
        assert isinstance(message, str), f"{language}/{case_id}: {message!r}"
        assert not message.startswith("UNBLOCKED"), f"{language}/{case_id}: запрос прошёл — {message}"
        if token is not None:
            assert token in message.lower(), f"{language}/{case_id}: нет токена {token!r} в {message!r}"


def _assert_positives(result: JsonObject, language: str) -> None:
    positives = require_json_object(result["positives"], "positives")
    assert positives["get_manifest"] == 200, f"{language}: {positives}"
    assert positives["manifest_has_capabilities"] is True, f"{language}: {positives}"
    assert positives["redirect_followed"] == 200, f"{language}: redirect не прошёл — {positives}"
    assert positives["post_method_not_allowed"] == 405, f"{language}: {positives}"
    assert positives["head_status"] in {200, 405}, f"{language}: {positives}"


@pytest.mark.asyncio
@pytest.mark.parametrize("language", ["python", "javascript", "typescript", "go", "csharp"])
async def test_http_ssrf_matrix_blocks_private_and_allows_gateway_loopback(
    sandbox_services: dict[str, str],
    language: CapabilityLanguage,
) -> None:
    """Все SSRF-кейсы режутся gateway одинаково из любого языка; manifest gateway доступен."""
    manifest_raw = await fetch_manifest(sandbox_services)
    manifest = CapabilityManifest.model_validate(manifest_raw)
    gateway = sandbox_services["capability_gateway"]
    state: JsonObject = {
        "cases": {case_id: url for case_id, (url, _token) in SSRF_CASES.items()},
        "manifest_url": f"{gateway}/capability-gateway/api/v1/capabilities/manifest",
        "redirect_url": f"{gateway}/capability-gateway/api/v1/capabilities/manifest/",
    }
    body = await _post_execute(
        sandbox_services,
        language,
        _execute_payload(language, _LANGUAGE_CODE[language](), state=state, manifest=manifest),
    )
    assert body.status == "completed", body.error.message if body.error is not None else body
    result = require_json_object(body.result, "result")
    _assert_cases_blocked(result, language)
    _assert_positives(result, language)
