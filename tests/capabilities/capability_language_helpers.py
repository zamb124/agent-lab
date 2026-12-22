"""Общие проверки capability против реальных сервисов для каждого языка sandbox."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from pydantic import TypeAdapter

from apps.flows.tools.builtin_catalog import builtin_tools
from core.capabilities import CapabilityLanguage, CapabilityManifest
from core.capabilities.domain import CapabilityDomain
from core.ui_document.protocol import CONVERSATION_SLOT_ID

SDK_POLICY = TypeAdapter(dict[str, list[str]]).validate_json(
    (Path(__file__).resolve().parents[2] / "core/capabilities/sandbox_libraries.json").read_bytes()
)

STATIC_PLATFORM_CAPABILITIES = {
    "calendar.list",
    "channel.send",
    "channel.send_with_buttons",
    "files.create",
    "files.replace",
    "files.edit",
    "files.delete",
    "files.get_bytes",
    "files.get_metadata",
    "files.read",
    "http.delete",
    "http.get",
    "http.head",
    "http.patch",
    "http.post",
    "http.put",
    "http.request",
    "log.debug",
    "log.error",
    "log.info",
    "log.warning",
    "platform.request",
    "state.add_agent_message",
    "state.add_user_message",
    "state.extract_json",
    "state.find_file",
    "state.get_files",
    "state.get_messages",
    "state.get_nested",
    "state.get_tool_result",
    "state.get_user",
    "state.merge",
    "state.set_nested",
    "text.format_markdown",
    "text.summarize",
    "trace.event",
    "ui.navigate",
    "ui.render",
    "voice.synthesize_speech",
    "voice.transcribe_audio",
}
INTERRUPT_PLATFORM_CAPABILITIES = {"flow.ask_user"}

FLOW_UI_SMOKE_TEXT = "capability smoke card"
FLOW_UI_CAPABILITY_NAMES = ("ui.render", "ui.navigate")


def flow_ui_smoke_state() -> dict[str, object]:
    """Один payload ui-эффектов для всех языков sandbox: карточка в ленту и переход на страницу."""
    return {
        "slot_id": CONVERSATION_SLOT_ID,
        "page_id": "main",
        "blocks": [{"type": "text", "block_id": "smoke-card", "markdown": FLOW_UI_SMOKE_TEXT}],
    }


def is_ephemeral_tool_capability_name(capability_name: str) -> bool:
    if not capability_name.startswith("tools."):
        return False
    tool_id = capability_name.removeprefix("tools.")
    if tool_id.startswith("mcp_"):
        return True
    if "_api_" in tool_id:
        return True
    if tool_id.startswith("capability-"):
        return True
    return False


def assert_domain_methods[Client](
    manifest: CapabilityManifest, domain: CapabilityDomain[Client], client: type[Client],
) -> None:
    names = {item.name for item in manifest.capabilities}
    assert {f"{domain.name}.{method}" for method in domain.names} <= names
    public = {name for name in dir(client) if not name.startswith("_") and callable(getattr(client, name))}
    assert domain.names <= public


def documented_tool_names() -> set[str]:
    return {f"tools.{tool.name}" for tool in builtin_tools().values() if tool.listed_in_platform_tool_docs}


def required_sdk_names() -> set[str]:
    return {
        "files.create",
        "files.get_bytes",
        "http.request",
        "text.summarize",
        "text.format_markdown",
        "voice.transcribe_audio",
        "voice.synthesize_speech",
        "tools.calculator",
    } | documented_tool_names()


EXPECTED_FILE_BASE64 = "Y2FwYWJpbGl0eSBzbW9rZQ=="


def go_exported_name(raw: str) -> str:
    parts: list[str] = []
    current: list[str] = []
    for ch in raw:
        if ch.isalnum():
            current.append(ch)
        elif current:
            parts.append("".join(current))
            current = []
    if current:
        parts.append("".join(current))
    if not parts:
        return "Call"
    name = "".join(part[:1].upper() + part[1:] for part in parts)
    if name[:1].isdigit():
        name = f"Call{name}"
    return name


def sdk_pairs(manifest: CapabilityManifest, language: CapabilityLanguage) -> set[tuple[str, str]]:
    pairs: set[tuple[str, str]] = set()
    for item in manifest.capabilities:
        name = item.name
        if not (
            name in STATIC_PLATFORM_CAPABILITIES | INTERRUPT_PLATFORM_CAPABILITIES
            or name.startswith(("wiki.", "documents.", "networkle.", "sync.", "rag.", "worktracker.", "tables.", "db."))
            or (name.startswith("tools.") and not is_ephemeral_tool_capability_name(name))
        ):
            continue
        namespace, method = name.split(".", 1)
        method = item.sdk_method or method
        if language in ("go", "csharp"):
            method = go_exported_name(method)
        pairs.add((item.sdk_namespace or namespace, method))
    return pairs


def sdk_presence_code(language: str, pairs: list[tuple[str, str]]) -> str:
    if language == "python":
        lines = ["async def inspect_sdk(args, state):", "    checks = []"]
        for namespace, method in pairs:
            lines.append(f"    _ = {namespace}.{method}")
            lines.append(f"    checks.append({namespace + '.' + method!r})")
        lines.append("    return {'sdk_method_count': len(checks)}")
        return "\n".join(lines) + "\n"

    if language in {"javascript", "typescript"}:
        lines = ["async function inspectSdk(args, state) {", "  const checks = [];"]
        for namespace, method in pairs:
            label = namespace + "." + method
            lines.append(
                f"  if (typeof globalThis[{namespace!r}][{method!r}] !== 'function') "
                f"throw new Error('missing SDK method: {label}');"
            )
            lines.append(f"  checks.push({label!r});")
        lines.append("  return {sdk_method_count: checks.length};")
        lines.append("}")
        return "\n".join(lines) + "\n"

    if language == "go":
        lines = [
            "package main",
            "",
            "func InspectSDK(args map[string]any, state map[string]any) (any, error) {",
            "    checks := 0",
        ]
        for namespace, method in pairs:
            lines.append(f"    _ = {namespace}.{method}")
            lines.append("    checks++")
        lines.append('    return map[string]any{"sdk_method_count": checks}, nil')
        lines.append("}")
        return "\n".join(lines) + "\n"

    if language == "csharp":
        lines = [
            "using System;",
            "using System.Collections.Generic;",
            "using System.Threading.Tasks;",
            "",
            "async Task<object?> InspectSDK(Dictionary<string, object?> args, Dictionary<string, object?> state)",
            "{",
            "    var checks = 0;",
        ]
        for index, (namespace, method) in enumerate(pairs):
            lines.append(
                "    Func<Dictionary<string, object?>, Task<object?>> "
                f"methodRef{index} = {namespace}.{method};"
            )
            lines.append(f"    _ = methodRef{index};")
            lines.append("    checks++;")
        lines.append(
            '    return new Dictionary<string, object?> { ["sdk_method_count"] = checks };'
        )
        lines.append("}")
        return "\n".join(lines) + "\n"

    raise AssertionError(f"Unsupported language: {language}")


def static_capability_code(language: str) -> str:
    if language == "python":
        return """
async def run(args, state):
    results = {}
    async def call(name, kwargs):
        result = await capability(name, **kwargs)
        results[name] = result
        return result

    await call("calendar.list", state["meeting_window"])
    created = await call("files.create", {
        "content": "capability smoke",
        "original_name": state["file_name"],
        "content_mode": "raw",
    })
    results["files.create"] = created["file_id"]
    file_bytes = await call("files.get_bytes", {"file_id": created["file_id"]})
    results["files.get_bytes"] = file_bytes["content_base64"]
    metadata = await call("files.get_metadata", {"file_id": created["file_id"]})
    results["files.get_metadata"] = metadata["file_id"]
    read_result = await call("files.read", {"file_ids": [created["file_id"]]})
    results["files.read"] = read_result["files"][0]["results"][0]["result"]
    replaced = await call("files.replace", {
        "file_id": created["file_id"],
        "content": "capability replaced",
        "content_mode": "raw",
    })
    results["files.replace"] = replaced["file_id"]
    edited = await call("files.edit", {
        "file_id": created["file_id"],
        "search_text": "replaced",
        "replacement_text": "edited",
    })
    results["files.edit"] = edited["replacements"]
    deleted = await call("files.delete", {"file_id": created["file_id"]})
    results["files.delete"] = deleted["deleted"]
    http_result = await call("http.request", {"method": "GET", "url": state["manifest_url"], "timeout_seconds": 10})
    results["http.request"] = http_result["status_code"]
    for method in ["get", "post", "put", "patch", "delete", "head"]:
        payload = {"url": state["echo_url"], "timeout_seconds": 10}
        if method in {"post", "put", "patch"}:
            payload["json"] = {"method": method}
        http_method_result = await call(f"http.{method}", payload)
        results[f"http.{method}"] = http_method_result["status_code"]
    platform_result = await call("platform.request", {
        "service": "sandbox",
        "method": "GET",
        "path": "/sandbox/api/v1/capabilities/manifest",
        "timeout_seconds": 10,
    })
    results["platform.request"] = platform_result["version"]
    for level in ["debug", "info", "warning", "error"]:
        log_result = await call(f"log.{level}", {"message": f"capability {level}", "fields": {"language": "python"}})
        results[f"log.{level}"] = log_result["logged"]
    nested = await call("state.get_nested", {"path": "nested.value", "default": "missing"})
    results["state.get_nested"] = nested
    set_nested = await call("state.set_nested", {"path": "nested.value", "value": "updated"})
    results["state.set_nested"] = set_nested["value"]
    merge = await call("state.merge", {"updates": {"merged": {"ok": True}}})
    results["state.merge"] = merge["state"]["merged"]["ok"]
    files_state = await call("state.get_files", {})
    results["state.get_files"] = len(files_state)
    found_file = await call("state.find_file", {"original_name": "state-file.txt"})
    results["state.find_file"] = found_file["original_name"]
    user = await call("state.get_user", {})
    results["state.get_user"] = user["id"]
    tool_result = await call("state.get_tool_result", {"tool_name": "seed_tool"})
    results["state.get_tool_result"] = tool_result["ok"]
    messages_before = await call("state.get_messages", {})
    results["state.get_messages"] = len(messages_before)
    user_message = await call("state.add_user_message", {"content": "hello user"})
    results["state.add_user_message"] = user_message["role"]
    agent_message = await call("state.add_agent_message", {"content": "hello agent"})
    results["state.add_agent_message"] = agent_message["role"]
    flow_ui = state["flow_ui"]
    await call("ui.render", {"slot_id": flow_ui["slot_id"], "blocks": flow_ui["blocks"]})
    await call("ui.navigate", {"page_id": flow_ui["page_id"]})
    extracted = await call("state.extract_json", {"text": "```json\\n{\\"ok\\": true}\\n```"})
    results["state.extract_json"] = extracted["ok"]
    channel_sent = await call("channel.send", {"content": "queued message"})
    results["channel.send"] = channel_sent["queued"]
    channel_buttons = await call("channel.send_with_buttons", {"content": "queued buttons", "buttons": ["A", "B"]})
    results["channel.send_with_buttons"] = channel_buttons["queued"]
    trace_event = await call("trace.event", {"event_type": "capability.test", "attributes": {"language": "python"}})
    results["trace.event"] = trace_event["recorded"]
    summary = await call("text.summarize", {
        "text": "Capability smoke text",
        "provider": "mock",
        "model": "mock-gpt-4",
        "max_output_tokens": 32,
    })
    results["text.summarize"] = summary["summary"]
    markdown = await call("text.format_markdown", {
        "text": "Title\\nItem one",
    })
    results["text.format_markdown"] = markdown["markdown"]
    speech = await call("voice.synthesize_speech", {
        "text": "Capability smoke speech",
        "provider": "mock",
        "response_format": "wav",
        "file_name": state["speech_file_name"],
    })
    results["voice.synthesize_speech"] = speech["file_id"]
    transcript = await call("voice.transcribe_audio", {"file_id": speech["file_id"], "provider": "mock", "language": "ru"})
    results["voice.transcribe_audio"] = transcript["text"]
    state["capability_results"] = results
    return {"capability_results": results}
"""

    if language in {"javascript", "typescript"}:
        return """
async function run(args, state) {
  const results = {};
  async function call(name, kwargs) {
    const result = await capability(name, kwargs);
    results[name] = result;
    return result;
  }
  await call("calendar.list", state.meeting_window);
  const created = await call("files.create", {
    content: "capability smoke",
    original_name: state.file_name,
    content_mode: "raw",
  });
  results["files.create"] = created.file_id;
  const fileBytes = await call("files.get_bytes", {file_id: created.file_id});
  results["files.get_bytes"] = fileBytes.content_base64;
  const metadata = await call("files.get_metadata", {file_id: created.file_id});
  results["files.get_metadata"] = metadata.file_id;
  const readResult = await call("files.read", {file_ids: [created.file_id]});
  results["files.read"] = readResult.files[0].results[0].result;
  const replaced = await call("files.replace", {
    file_id: created.file_id,
    content: "capability replaced",
    content_mode: "raw",
  });
  results["files.replace"] = replaced.file_id;
  const edited = await call("files.edit", {
    file_id: created.file_id,
    search_text: "replaced",
    replacement_text: "edited",
  });
  results["files.edit"] = edited.replacements;
  const deleted = await call("files.delete", {file_id: created.file_id});
  results["files.delete"] = deleted.deleted;
  const httpResult = await call("http.request", {method: "GET", url: state.manifest_url, timeout_seconds: 10});
  results["http.request"] = httpResult.status_code;
  for (const method of ["get", "post", "put", "patch", "delete", "head"]) {
    const payload = {url: state.echo_url, timeout_seconds: 10};
    if (["post", "put", "patch"].includes(method)) payload.json = {method};
    const httpMethodResult = await call(`http.${method}`, payload);
    results[`http.${method}`] = httpMethodResult.status_code;
  }
  const platformResult = await call("platform.request", {
    service: "sandbox",
    method: "GET",
    path: "/sandbox/api/v1/capabilities/manifest",
    timeout_seconds: 10,
  });
  results["platform.request"] = platformResult.version;
  for (const level of ["debug", "info", "warning", "error"]) {
    const logResult = await call(`log.${level}`, {message: `capability ${level}`, fields: {language: "javascript"}});
    results[`log.${level}`] = logResult.logged;
  }
  results["state.get_nested"] = await call("state.get_nested", {path: "nested.value", default: "missing"});
  results["state.set_nested"] = (await call("state.set_nested", {path: "nested.value", value: "updated"})).value;
  results["state.merge"] = (await call("state.merge", {updates: {merged: {ok: true}}})).state.merged.ok;
  results["state.get_files"] = (await call("state.get_files", {})).length;
  results["state.find_file"] = (await call("state.find_file", {original_name: "state-file.txt"})).original_name;
  results["state.get_user"] = (await call("state.get_user", {})).id;
  results["state.get_tool_result"] = (await call("state.get_tool_result", {tool_name: "seed_tool"})).ok;
  results["state.get_messages"] = (await call("state.get_messages", {})).length;
  results["state.add_user_message"] = (await call("state.add_user_message", {content: "hello user"})).role;
  results["state.add_agent_message"] = (await call("state.add_agent_message", {content: "hello agent"})).role;
  const flowUi = state.flow_ui;
  await call("ui.render", {slot_id: flowUi.slot_id, blocks: flowUi.blocks});
  await call("ui.navigate", {page_id: flowUi.page_id});
  results["state.extract_json"] = (await call("state.extract_json", {text: "```json\\n{\\"ok\\": true}\\n```"})).ok;
  results["channel.send"] = (await call("channel.send", {content: "queued message"})).queued;
  results["channel.send_with_buttons"] = (await call("channel.send_with_buttons", {content: "queued buttons", buttons: ["A", "B"]})).queued;
  results["trace.event"] = (await call("trace.event", {event_type: "capability.test", attributes: {language: "javascript"}})).recorded;
  const summary = await call("text.summarize", {
    text: "Capability smoke text",
    provider: "mock",
    model: "mock-gpt-4",
    max_output_tokens: 32,
  });
  results["text.summarize"] = summary.summary;
  const markdown = await call("text.format_markdown", {
    text: "Title\\nItem one",
  });
  results["text.format_markdown"] = markdown.markdown;
  const speech = await call("voice.synthesize_speech", {
    text: "Capability smoke speech",
    provider: "mock",
    response_format: "wav",
    file_name: state.speech_file_name,
  });
  results["voice.synthesize_speech"] = speech.file_id;
  const transcript = await call("voice.transcribe_audio", {file_id: speech.file_id, provider: "mock", language: "ru"});
  results["voice.transcribe_audio"] = transcript.text;
  state.capability_results = results;
  return {capability_results: results};
}
"""

    if language == "go":
        return """
package main

func Run(args map[string]any, state map[string]any) (any, error) {
    results := map[string]any{}
    call := func(name string, kwargs map[string]any) (any, error) {
        result, err := Capability(name, kwargs)
        if err != nil {
            return nil, err
        }
        results[name] = result
        return result, nil
    }
    callObj := func(name string, kwargs map[string]any) (map[string]any, error) {
        result, err := call(name, kwargs)
        if err != nil {
            return nil, err
        }
        return result.(map[string]any), nil
    }

    if _, err := call("calendar.list", state["meeting_window"].(map[string]any)); err != nil {
        return nil, err
    }
    created, err := callObj("files.create", map[string]any{
        "content": "capability smoke",
        "original_name": state["file_name"],
        "content_mode": "raw",
    })
    if err != nil {
        return nil, err
    }
    results["files.create"] = created["file_id"]

    fileBytes, err := callObj("files.get_bytes", map[string]any{"file_id": created["file_id"]})
    if err != nil {
        return nil, err
    }
    results["files.get_bytes"] = fileBytes["content_base64"]

    metadata, err := callObj("files.get_metadata", map[string]any{"file_id": created["file_id"]})
    if err != nil {
        return nil, err
    }
    results["files.get_metadata"] = metadata["file_id"]

    readResult, err := callObj("files.read", map[string]any{
        "file_ids": []any{created["file_id"]},
    })
    if err != nil {
        return nil, err
    }
    readFiles := readResult["files"].([]any)
    readFile := readFiles[0].(map[string]any)
    readResults := readFile["results"].([]any)
    results["files.read"] = readResults[0].(map[string]any)["result"]

    replaced, err := callObj("files.replace", map[string]any{
        "file_id": created["file_id"],
        "content": "capability replaced",
        "content_mode": "raw",
    })
    if err != nil {
        return nil, err
    }
    results["files.replace"] = replaced["file_id"]

    edited, err := callObj("files.edit", map[string]any{
        "file_id": created["file_id"],
        "search_text": "replaced",
        "replacement_text": "edited",
    })
    if err != nil {
        return nil, err
    }
    results["files.edit"] = edited["replacements"]

    deleted, err := callObj("files.delete", map[string]any{"file_id": created["file_id"]})
    if err != nil {
        return nil, err
    }
    results["files.delete"] = deleted["deleted"]

    httpResult, err := callObj("http.request", map[string]any{
        "method": "GET",
        "url": state["manifest_url"],
        "timeout_seconds": 10,
    })
    if err != nil {
        return nil, err
    }
    results["http.request"] = httpResult["status_code"]

    for _, method := range []string{"get", "post", "put", "patch", "delete", "head"} {
        payload := map[string]any{"url": state["echo_url"], "timeout_seconds": 10}
        if method == "post" || method == "put" || method == "patch" {
            payload["json"] = map[string]any{"method": method}
        }
        httpMethodResult, err := callObj("http." + method, payload)
        if err != nil {
            return nil, err
        }
        results["http." + method] = httpMethodResult["status_code"]
    }

    platformResult, err := callObj("platform.request", map[string]any{
        "service": "sandbox",
        "method": "GET",
        "path": "/sandbox/api/v1/capabilities/manifest",
        "timeout_seconds": 10,
    })
    if err != nil {
        return nil, err
    }
    results["platform.request"] = platformResult["version"]

    for _, level := range []string{"debug", "info", "warning", "error"} {
        logResult, err := callObj("log." + level, map[string]any{
            "message": "capability " + level,
            "fields": map[string]any{"language": "go"},
        })
        if err != nil {
            return nil, err
        }
        results["log." + level] = logResult["logged"]
    }

    nested, err := call("state.get_nested", map[string]any{"path": "nested.value", "default": "missing"})
    if err != nil { return nil, err }
    results["state.get_nested"] = nested
    setNested, err := callObj("state.set_nested", map[string]any{"path": "nested.value", "value": "updated"})
    if err != nil { return nil, err }
    results["state.set_nested"] = setNested["value"]
    merge, err := callObj("state.merge", map[string]any{"updates": map[string]any{"merged": map[string]any{"ok": true}}})
    if err != nil { return nil, err }
    results["state.merge"] = merge["state"].(map[string]any)["merged"].(map[string]any)["ok"]
    filesState, err := call("state.get_files", map[string]any{})
    if err != nil { return nil, err }
    results["state.get_files"] = len(filesState.([]any))
    foundFile, err := callObj("state.find_file", map[string]any{"original_name": "state-file.txt"})
    if err != nil { return nil, err }
    results["state.find_file"] = foundFile["original_name"]
    user, err := callObj("state.get_user", map[string]any{})
    if err != nil { return nil, err }
    results["state.get_user"] = user["id"]
    toolResult, err := callObj("state.get_tool_result", map[string]any{"tool_name": "seed_tool"})
    if err != nil { return nil, err }
    results["state.get_tool_result"] = toolResult["ok"]
    messagesBefore, err := call("state.get_messages", map[string]any{})
    if err != nil { return nil, err }
    results["state.get_messages"] = len(messagesBefore.([]any))
    userMessage, err := callObj("state.add_user_message", map[string]any{"content": "hello user"})
    if err != nil { return nil, err }
    results["state.add_user_message"] = userMessage["role"]
    agentMessage, err := callObj("state.add_agent_message", map[string]any{"content": "hello agent"})
    if err != nil { return nil, err }
    results["state.add_agent_message"] = agentMessage["role"]
    flowUi := state["flow_ui"].(map[string]any)
    _, err = call("ui.render", map[string]any{"slot_id": flowUi["slot_id"], "blocks": flowUi["blocks"]})
    if err != nil { return nil, err }
    _, err = call("ui.navigate", map[string]any{"page_id": flowUi["page_id"]})
    if err != nil { return nil, err }
    extracted, err := callObj("state.extract_json", map[string]any{"text": "```json\\n{\\"ok\\": true}\\n```"})
    if err != nil { return nil, err }
    results["state.extract_json"] = extracted["ok"]
    channelSent, err := callObj("channel.send", map[string]any{"content": "queued message"})
    if err != nil { return nil, err }
    results["channel.send"] = channelSent["queued"]
    channelButtons, err := callObj("channel.send_with_buttons", map[string]any{"content": "queued buttons", "buttons": []any{"A", "B"}})
    if err != nil { return nil, err }
    results["channel.send_with_buttons"] = channelButtons["queued"]
    traceEvent, err := callObj("trace.event", map[string]any{"event_type": "capability.test", "attributes": map[string]any{"language": "go"}})
    if err != nil { return nil, err }
    results["trace.event"] = traceEvent["recorded"]

    summary, err := callObj("text.summarize", map[string]any{
        "text": "Capability smoke text",
        "provider": "mock",
        "model": "mock-gpt-4",
        "max_output_tokens": 32,
    })
    if err != nil {
        return nil, err
    }
    results["text.summarize"] = summary["summary"]

    markdown, err := callObj("text.format_markdown", map[string]any{
        "text": "Title\\nItem one",
    })
    if err != nil {
        return nil, err
    }
    results["text.format_markdown"] = markdown["markdown"]

    speech, err := callObj("voice.synthesize_speech", map[string]any{
        "text": "Capability smoke speech",
        "provider": "mock",
        "response_format": "wav",
        "file_name": state["speech_file_name"],
    })
    if err != nil {
        return nil, err
    }
    results["voice.synthesize_speech"] = speech["file_id"]

    transcript, err := callObj("voice.transcribe_audio", map[string]any{
        "file_id": speech["file_id"],
        "provider": "mock",
        "language": "ru",
    })
    if err != nil {
        return nil, err
    }
    results["voice.transcribe_audio"] = transcript["text"]

    state["capability_results"] = results
    return map[string]any{"capability_results": results}, nil
}
"""

    if language == "csharp":
        return """
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;

async Task<object?> Run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    var results = new Dictionary<string, object?>();
    async Task<object?> Call(string name, Dictionary<string, object?> kwargs)
    {
        var result = await Capability(name, kwargs);
        results[name] = result;
        return result;
    }
    async Task<Dictionary<string, object?>> CallObj(string name, Dictionary<string, object?> kwargs)
    {
        return (Dictionary<string, object?>) (await Call(name, kwargs))!;
    }

    await Call("calendar.list", (Dictionary<string, object?>) state["meeting_window"]!);
    var created = await CallObj("files.create", new Dictionary<string, object?> {
        ["content"] = "capability smoke",
        ["original_name"] = state["file_name"],
        ["content_mode"] = "raw",
    });
    results["files.create"] = created["file_id"];

    var fileBytes = await CallObj("files.get_bytes", new Dictionary<string, object?> {
        ["file_id"] = created["file_id"],
    });
    results["files.get_bytes"] = fileBytes["content_base64"];

    var metadata = await CallObj("files.get_metadata", new Dictionary<string, object?> {
        ["file_id"] = created["file_id"],
    });
    results["files.get_metadata"] = metadata["file_id"];

    var readResult = await CallObj("files.read", new Dictionary<string, object?> {
        ["file_ids"] = new List<object?> { created["file_id"] },
    });
    var readFiles = (List<object?>) readResult["files"]!;
    var readFile = (Dictionary<string, object?>) readFiles[0]!;
    var readResults = (List<object?>) readFile["results"]!;
    results["files.read"] = ((Dictionary<string, object?>) readResults[0]!)["result"];
    var replaced = await CallObj("files.replace", new Dictionary<string, object?> {
        ["file_id"] = created["file_id"],
        ["content"] = "capability replaced",
        ["content_mode"] = "raw",
    });
    results["files.replace"] = replaced["file_id"];
    var edited = await CallObj("files.edit", new Dictionary<string, object?> {
        ["file_id"] = created["file_id"],
        ["search_text"] = "replaced",
        ["replacement_text"] = "edited",
    });
    results["files.edit"] = edited["replacements"];
    var deleted = await CallObj("files.delete", new Dictionary<string, object?> {
        ["file_id"] = created["file_id"],
    });
    results["files.delete"] = deleted["deleted"];

    var httpResult = await CallObj("http.request", new Dictionary<string, object?> {
        ["method"] = "GET",
        ["url"] = state["manifest_url"],
        ["timeout_seconds"] = 10,
    });
    results["http.request"] = httpResult["status_code"];

    foreach (var method in new[] {"get", "post", "put", "patch", "delete", "head"})
    {
        var payload = new Dictionary<string, object?> {
            ["url"] = state["echo_url"],
            ["timeout_seconds"] = 10,
        };
        if (new[] {"post", "put", "patch"}.Contains(method))
        {
            payload["json"] = new Dictionary<string, object?> { ["method"] = method };
        }
        var httpMethodResult = await CallObj($"http.{method}", payload);
        results[$"http.{method}"] = httpMethodResult["status_code"];
    }

    var platformResult = await CallObj("platform.request", new Dictionary<string, object?> {
        ["service"] = "sandbox",
        ["method"] = "GET",
        ["path"] = "/sandbox/api/v1/capabilities/manifest",
        ["timeout_seconds"] = 10,
    });
    results["platform.request"] = platformResult["version"];

    foreach (var level in new[] {"debug", "info", "warning", "error"})
    {
        var logResult = await CallObj($"log.{level}", new Dictionary<string, object?> {
            ["message"] = $"capability {level}",
            ["fields"] = new Dictionary<string, object?> { ["language"] = "csharp" },
        });
        results[$"log.{level}"] = logResult["logged"];
    }

    results["state.get_nested"] = await Call("state.get_nested", new Dictionary<string, object?> { ["path"] = "nested.value", ["default"] = "missing" });
    results["state.set_nested"] = (await CallObj("state.set_nested", new Dictionary<string, object?> { ["path"] = "nested.value", ["value"] = "updated" }))["value"];
    results["state.merge"] = ((Dictionary<string, object?>) ((Dictionary<string, object?>) (await CallObj("state.merge", new Dictionary<string, object?> {
        ["updates"] = new Dictionary<string, object?> { ["merged"] = new Dictionary<string, object?> { ["ok"] = true } },
    }))["state"]!)["merged"]!)["ok"];
    results["state.get_files"] = ((List<object?>) (await Call("state.get_files", new Dictionary<string, object?>()))!).Count;
    results["state.find_file"] = (await CallObj("state.find_file", new Dictionary<string, object?> { ["original_name"] = "state-file.txt" }))["original_name"];
    results["state.get_user"] = (await CallObj("state.get_user", new Dictionary<string, object?>()))["id"];
    results["state.get_tool_result"] = (await CallObj("state.get_tool_result", new Dictionary<string, object?> { ["tool_name"] = "seed_tool" }))["ok"];
    results["state.get_messages"] = ((List<object?>) (await Call("state.get_messages", new Dictionary<string, object?>()))!).Count;
    results["state.add_user_message"] = (await CallObj("state.add_user_message", new Dictionary<string, object?> { ["content"] = "hello user" }))["role"];
    results["state.add_agent_message"] = (await CallObj("state.add_agent_message", new Dictionary<string, object?> { ["content"] = "hello agent" }))["role"];
    var flowUi = (Dictionary<string, object?>) state["flow_ui"]!;
    await Call("ui.render", new Dictionary<string, object?> {
        ["slot_id"] = flowUi["slot_id"],
        ["blocks"] = flowUi["blocks"],
    });
    await Call("ui.navigate", new Dictionary<string, object?> { ["page_id"] = flowUi["page_id"] });
    results["state.extract_json"] = (await CallObj("state.extract_json", new Dictionary<string, object?> { ["text"] = "```json\\n{\\"ok\\": true}\\n```" }))["ok"];
    results["channel.send"] = (await CallObj("channel.send", new Dictionary<string, object?> { ["content"] = "queued message" }))["queued"];
    results["channel.send_with_buttons"] = (await CallObj("channel.send_with_buttons", new Dictionary<string, object?> {
        ["content"] = "queued buttons",
        ["buttons"] = new List<object?> {"A", "B"},
    }))["queued"];
    results["trace.event"] = (await CallObj("trace.event", new Dictionary<string, object?> {
        ["event_type"] = "capability.test",
        ["attributes"] = new Dictionary<string, object?> { ["language"] = "csharp" },
    }))["recorded"];

    var summary = await CallObj("text.summarize", new Dictionary<string, object?> {
        ["text"] = "Capability smoke text",
        ["provider"] = "mock",
        ["model"] = "mock-gpt-4",
        ["max_output_tokens"] = 32,
    });
    results["text.summarize"] = summary["summary"];

    var markdown = await CallObj("text.format_markdown", new Dictionary<string, object?> {
        ["text"] = "Title\\nItem one",
    });
    results["text.format_markdown"] = markdown["markdown"];

    var speech = await CallObj("voice.synthesize_speech", new Dictionary<string, object?> {
        ["text"] = "Capability smoke speech",
        ["provider"] = "mock",
        ["response_format"] = "wav",
        ["file_name"] = state["speech_file_name"],
    });
    results["voice.synthesize_speech"] = speech["file_id"];

    var transcript = await CallObj("voice.transcribe_audio", new Dictionary<string, object?> {
        ["file_id"] = speech["file_id"],
        ["provider"] = "mock",
        ["language"] = "ru",
    });
    results["voice.transcribe_audio"] = transcript["text"];

    state["capability_results"] = results;
    return new Dictionary<string, object?> { ["capability_results"] = results };
}
"""

    raise AssertionError(f"Unsupported language: {language}")


def interrupt_capability_code(language: str) -> str:
    if language == "python":
        return """
async def run(args, state):
    await flow.ask_user(question="Need input")
    return {"unreachable": True}
"""
    if language in {"javascript", "typescript"}:
        return """
async function run(args, state) {
  await flow.ask_user({question: "Need input"});
  return {unreachable: true};
}
"""
    if language == "go":
        return """
package main

func Run(args map[string]any, state map[string]any) (any, error) {
    _, err := flow.AskUser(map[string]any{"question": "Need input"})
    if err != nil {
        return nil, err
    }
    return map[string]any{"unreachable": true}, nil
}
"""
    if language == "csharp":
        return """
using System.Collections.Generic;
using System.Threading.Tasks;

async Task<object?> Run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    await flow.AskUser(new Dictionary<string, object?> { ["question"] = "Need input" });
    return new Dictionary<string, object?> { ["unreachable"] = true };
}
"""
    raise AssertionError(f"Unsupported language: {language}")


def cross_language_tool_code(language: str) -> str:
    if language == "python":
        return """
async def run(args, state):
    outputs = {}
    for language, tool_id in state["tool_ids"].items():
        result = await tools.call(tool_id, value=language)
        outputs[language] = result
    state["cross_language_results"] = outputs
    return {"cross_language_results": outputs}
"""

    if language in {"javascript", "typescript"}:
        return """
async function run(args, state) {
  const outputs = {};
  for (const [language, toolId] of Object.entries(state.tool_ids)) {
    outputs[language] = await tools.call(toolId, {value: language});
  }
  state.cross_language_results = outputs;
  return {cross_language_results: outputs};
}
"""

    if language == "go":
        return """
package main

func Run(args map[string]any, state map[string]any) (any, error) {
    outputs := map[string]any{}
    toolIDs := state["tool_ids"].(map[string]any)
    for language, rawToolID := range toolIDs {
        result, err := tools.Call(rawToolID.(string), map[string]any{"value": language})
        if err != nil {
            return nil, err
        }
        outputs[language] = result
    }
    state["cross_language_results"] = outputs
    return map[string]any{"cross_language_results": outputs}, nil
}
"""

    if language == "csharp":
        return """
using System.Collections.Generic;
using System.Threading.Tasks;

async Task<object?> Run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    var outputs = new Dictionary<string, object?>();
    var toolIds = (Dictionary<string, object?>) state["tool_ids"]!;
    foreach (var pair in toolIds)
    {
        outputs[pair.Key] = await tools.Call(pair.Value!.ToString()!, new Dictionary<string, object?> {
            ["value"] = pair.Key,
        });
    }
    state["cross_language_results"] = outputs;
    return new Dictionary<string, object?> { ["cross_language_results"] = outputs };
}
"""

    raise AssertionError(f"Unsupported language: {language}")


def tool_payloads(tool_ids: Mapping[str, str]) -> list[dict[str, object]]:
    schema = {
        "type": "object",
        "properties": {"value": {"type": "string"}},
        "required": ["value"],
        "additionalProperties": False,
    }
    return [
        {
            "tool_id": tool_ids["python"],
            "title": "Python capability test tool",
            "description": "Python tool used by cross-language capability tests.",
            "language": "python",
            "code": (
                "async def python_tool(args, state):\n"
                "    value = str(args['value'])\n"
                "    state['tool_python_seen'] = value\n"
                "    return {'tool_language': 'python', 'value': value}\n"
            ),
            "parameters_schema": schema,
            "tags": ["capability-test"],
        },
        {
            "tool_id": tool_ids["javascript"],
            "title": "JavaScript capability test tool",
            "description": "JavaScript tool used by cross-language capability tests.",
            "language": "javascript",
            "code": (
                "async function javascriptTool(args, state) {\n"
                "  const value = String(args.value);\n"
                "  state.tool_javascript_seen = value;\n"
                "  return {tool_language: 'javascript', value};\n"
                "}\n"
            ),
            "parameters_schema": schema,
            "tags": ["capability-test"],
        },
        {
            "tool_id": tool_ids["typescript"],
            "title": "TypeScript capability test tool",
            "description": "TypeScript tool used by cross-language capability tests.",
            "language": "typescript",
            "code": (
                "async function typescriptTool(args: {value: string}, state: Record<string, unknown>) {\n"
                "  const value = String(args.value);\n"
                "  state.tool_typescript_seen = value;\n"
                "  return {tool_language: 'typescript', value};\n"
                "}\n"
            ),
            "parameters_schema": schema,
            "tags": ["capability-test"],
        },
        {
            "tool_id": tool_ids["go"],
            "title": "Go capability test tool",
            "description": "Go tool used by cross-language capability tests.",
            "language": "go",
            "code": (
                "package main\n\n"
                "func GoTool(args map[string]any, state map[string]any) (any, error) {\n"
                '    value := args["value"].(string)\n'
                '    state["tool_go_seen"] = value\n'
                '    return map[string]any{"tool_language": "go", "value": value}, nil\n'
                "}\n"
            ),
            "parameters_schema": schema,
            "tags": ["capability-test"],
        },
        {
            "tool_id": tool_ids["csharp"],
            "title": "C# capability test tool",
            "description": "C# tool used by cross-language capability tests.",
            "language": "csharp",
            "code": (
                "using System.Collections.Generic;\n"
                "using System.Threading.Tasks;\n\n"
                "Task<object?> CsharpTool(Dictionary<string, object?> args, Dictionary<string, object?> state)\n"
                "{\n"
                '    var value = args["value"]!.ToString()!;\n'
                '    state["tool_csharp_seen"] = value;\n'
                "    return Task.FromResult<object?>(new Dictionary<string, object?> {\n"
                '        ["tool_language"] = "csharp",\n'
                '        ["value"] = value,\n'
                "    });\n"
                "}\n"
            ),
            "parameters_schema": schema,
            "tags": ["capability-test"],
        },
    ]
