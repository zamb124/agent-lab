"""The diagnostics seen by the user address only their own source buffer."""

import json

from core.capabilities.lsp_bridge import LspDocumentBridge
from core.types import JsonObject, parse_json_value, require_json_object


def _diagnostic(line: int, column: int) -> JsonObject:
    point: JsonObject = {"line": line, "character": column}
    return {"range": {"start": point, "end": point}, "message": "example"}


def test_diagnostics_exclude_virtual_python_source_and_track_utf16() -> None:
    documents = LspDocumentBridge("python", "file:///workspace")
    document = {"uri": "file:///example.py", "version": 2, "text": "a💡\ndef run(args, state):\n    return 1"}
    payload = {"method": "textDocument/didOpen", "params": {"textDocument": document}}
    assert "from runtime import" in documents.to_server(json.dumps(payload))
    visible = [_diagnostic(0, 3), _diagnostic(2, 4)]
    virtual = [_diagnostic(0, 4), _diagnostic(1, 30), _diagnostic(5, 0)]
    report = {
        "method": "textDocument/publishDiagnostics",
        "params": {"uri": document["uri"], "version": 2, "diagnostics": [*visible, *virtual]},
    }
    response = require_json_object(parse_json_value(documents.to_editor(json.dumps(report)), "reply"))
    assert require_json_object(response["params"])["diagnostics"] == visible


def test_annotated_buffers_negotiate_full_sync_without_changing_other_features() -> None:
    response = {"result": {"capabilities": {"textDocumentSync": {"change": 2, "openClose": True}}}}
    raw = json.dumps(response)
    assert LspDocumentBridge("go", "file:///workspace").to_editor(raw) == raw
    projected = LspDocumentBridge("python", "file:///workspace").to_editor(raw)
    assert parse_json_value(projected, "response") == {
        "result": {"capabilities": {"textDocumentSync": {"change": 1, "openClose": True}}}
    }


def test_python_workspace_uses_the_session_sdk_root() -> None:
    documents = LspDocumentBridge("python", "file:///workspace")
    payload = {"method": "initialize", "params": {"capabilities": {}, "rootUri": "file:///workspace"}}
    frame = require_json_object(parse_json_value(documents.to_server(json.dumps(payload)), "initialize"))
    assert frame["params"] == {
        **payload["params"],
        "workspaceFolders": [{"uri": "file:///workspace", "name": "workspace"}],
    }


def test_node_workspace_uses_semantic_completions_from_the_first_request() -> None:
    options = {"preferences": {"quotePreference": "single"}, "tsserver": {"logVerbosity": "off"}}
    raw = json.dumps({"method": "initialize", "params": {"initializationOptions": options}})
    for language in ("javascript", "typescript"):
        documents = LspDocumentBridge(language, "file:///workspace")
        params = json.loads(documents.to_server(raw))["params"]
        assert params["initializationOptions"] == {
            **options, "tsserver": {"logVerbosity": "off", "useSyntaxServer": "never"},
        }
