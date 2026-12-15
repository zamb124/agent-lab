"""Отдельный процесс: language server stdio ↔ WebSocket на 127.0.0.1. Не привязан к granian worker.

Переписывает didOpen/didChange полным текстом с annotate_lsp_entrypoints: клиент (редактор)
всегда шлёт исходник без аннотаций, а типизация `run(args, state)` нужна серверу для completion.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

from websockets.asyncio.server import Server, ServerConnection, serve

from core.capabilities.lsp_stdio import (
    BRIDGE_PID_FILENAME,
    BRIDGE_PORT_FILENAME,
    drain_lsp_stderr,
    encode_lsp_rpc_frame,
    read_lsp_rpc_frame,
)
from core.capabilities.lsp_workspace import annotate_lsp_entrypoints
from core.logging import get_logger
from core.types import JsonObject, parse_json_value, require_json_array, require_json_object
from core.utils.background import run_with_log_context
from core.utils.process_env import child_process_env
from core.utils.tcp_port import listening_tcp_port

logger = get_logger(__name__)

_IDLE_TIMEOUT_SECONDS = 300.0


def bridge_invocation(argv: list[str]) -> tuple[str, Path, list[str], str]:
    """Аргументы процесса: session_id, корень vfs, JSON-список команды language server, язык."""
    if len(argv) != 5:
        raise RuntimeError("lsp bridge expects session_id, root, command json and language")
    session_id = argv[1].strip()
    root_raw = argv[2].strip()
    if session_id == "" or root_raw == "":
        raise RuntimeError("lsp bridge session_id and root are required")
    raw_command = require_json_array(
        parse_json_value(argv[3], "lsp bridge command"),
        "lsp bridge command",
    )
    command: list[str] = []
    for item in raw_command:
        if not isinstance(item, str) or item.strip() == "":
            raise RuntimeError("lsp bridge command must be a JSON list of non-empty strings")
        command.append(item)
    if command == []:
        raise RuntimeError("lsp bridge command must not be empty")
    language = argv[4].strip()
    return session_id, Path(root_raw), command, language


async def _run_bridge(session_id: str, root: Path, command: list[str], language: str) -> None:
    _ = (root / BRIDGE_PID_FILENAME).write_text(str(os.getpid()), encoding="utf-8")
    env = child_process_env()
    _ = env.pop("PYTHONPATH", None)
    env["PYTHONNOUSERSITE"] = "1"
    if language == "python":
        # The language server resolves Python from PATH before workspace settings arrive.
        executable_dir = Path(command[0]).parent
        env["VIRTUAL_ENV"] = str(executable_dir.parent)
        env["PATH"] = os.pathsep.join((str(executable_dir), env["PATH"]))
    process = await asyncio.create_subprocess_exec(
        *command,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=str(root),
        env=env,
    )
    if process.stdin is None or process.stdout is None:
        process.kill()
        raise RuntimeError("language server stdio is required")
    stdin = process.stdin
    stdout = process.stdout
    idle_handle: asyncio.TimerHandle | None = None
    server_holder: list[Server] = []

    def _arm_idle() -> None:
        nonlocal idle_handle
        loop = asyncio.get_running_loop()
        if idle_handle is not None:
            idle_handle.cancel()
        idle_handle = loop.call_later(_IDLE_TIMEOUT_SECONDS, _request_shutdown)

    def _request_shutdown() -> None:
        if server_holder:
            server_holder[0].close()

    _ = run_with_log_context(
        drain_lsp_stderr(process, session_id),
        name=f"code_lsp.bridge_stderr.{session_id}",
        background_kind="code_lsp",
    )

    async def handler(connection: ServerConnection) -> None:
        _arm_idle()

        documents = LspDocumentBridge(language, root.as_uri())

        async def client_to_server() -> None:
            async for payload in connection:
                _arm_idle()
                if not isinstance(payload, str):
                    raise RuntimeError("language server websocket expects text frames")
                stdin.write(encode_lsp_rpc_frame(documents.to_server(payload)))
                await stdin.drain()

        async def server_to_client() -> None:
            while True:
                message = await read_lsp_rpc_frame(stdout)
                _arm_idle()
                await connection.send(documents.to_editor(message))

        try:
            _ = await asyncio.gather(client_to_server(), server_to_client())
        finally:
            _request_shutdown()

    port_file = root / BRIDGE_PORT_FILENAME
    try:
        async with serve(handler, "127.0.0.1", 0) as server:
            server_holder.append(server)
            sockets = server.sockets
            if not sockets:
                raise RuntimeError("language server bridge has no listening socket")
            port_raw = listening_tcp_port(sockets[0], label="language server bridge")
            _ = port_file.write_text(str(port_raw), encoding="utf-8")
            logger.info("code_lsp.bridge_listen", session_id=session_id, port=port_raw)
            _arm_idle()
            await server.wait_closed()
    finally:
        port_file.unlink(missing_ok=True)
        if process.returncode is None:
            process.terminate()
            try:
                _ = await asyncio.wait_for(process.wait(), timeout=5)
            except TimeoutError:
                process.kill()
                _ = await process.wait()


class LspDocumentBridge:
    """Apply virtual annotations only to complete snapshots of the editor buffer.

    Python adds type comments and a runtime import. Neither is visible in the
    editor. One diagnostic pointing past the source invalidates the entire
    CodeMirror update. Positions in the protocol are UTF-16 code units.
    """

    def __init__(self, language: str, workspace_uri: str) -> None:
        self.workspace_uri: str = workspace_uri
        self.language: str = language
        self._bounds: dict[str, tuple[int, list[int]]] = {}

    def _annotate(self, document: JsonObject, content: JsonObject) -> None:
        uri = document.get("uri")
        version = document.get("version")
        text = content.get("text")
        if not isinstance(uri, str) or not isinstance(version, int) or not isinstance(text, str):
            raise ValueError("LSP requires document URI, version and text")
        if self.language == "python":
            widths = [len(line.rstrip("\r").encode("utf-16-le")) // 2 for line in text.split("\n")]
            self._bounds[uri] = (version, widths)
        content["text"] = annotate_lsp_entrypoints(self.language, text)

    def to_server(self, payload: str) -> str:
        if self.language not in ("python", "typescript", "javascript"):
            return payload
        frame = require_json_object(parse_json_value(payload, "lsp client frame"))
        method = frame.get("method")
        if method == "initialize":
            params = require_json_object(frame["params"])
            if self.language == "python":
                # Pyright resolves the generated SDK stubs from this session's workspace.
                params["workspaceFolders"] = [{"uri": self.workspace_uri, "name": "workspace"}]
            else:
                # A syntax-only server answers early requests with local words instead of SDK members.
                options = require_json_object(params.get("initializationOptions") or {})
                server = require_json_object(options.get("tsserver", {}))
                options["tsserver"] = {**server, "useSyntaxServer": "never"}
                params["initializationOptions"] = options
            frame["params"] = params
            return json.dumps(frame, ensure_ascii=False)
        if method not in ("textDocument/didOpen", "textDocument/didChange", "textDocument/didClose"):
            return payload
        params = require_json_object(frame["params"])
        document = require_json_object(params["textDocument"])
        if method == "textDocument/didClose":
            uri = document.get("uri")
            if isinstance(uri, str):
                _ = self._bounds.pop(uri, None)
            return payload
        if method == "textDocument/didOpen":
            self._annotate(document, document)
            params["textDocument"] = document
        else:
            changes = require_json_array(params["contentChanges"])
            for index, raw in enumerate(changes):
                change = require_json_object(raw)
                if "range" in change:
                    raise ValueError("Annotated documents require full text synchronization")
                self._annotate(document, change)
                changes[index] = change
            params["contentChanges"] = changes
        frame["params"] = params
        return json.dumps(frame, ensure_ascii=False)

    def to_editor(self, payload: str) -> str:
        if self.language not in ("python", "typescript", "javascript"):
            return payload
        frame = require_json_object(parse_json_value(payload, "lsp server frame"))
        result = frame.get("result")
        capabilities = result.get("capabilities") if isinstance(result, dict) else None
        if isinstance(capabilities, dict) and "textDocumentSync" in capabilities:
            # Offsets of incremental edits refer to the original source, never the annotated text.
            sync = capabilities["textDocumentSync"]
            if isinstance(sync, dict) and sync.get("change") == 2:
                sync["change"] = 1
            elif sync == 2:
                capabilities["textDocumentSync"] = 1
            return json.dumps(frame, ensure_ascii=False)
        if frame.get("method") != "textDocument/publishDiagnostics":
            return payload
        params = require_json_object(frame["params"])
        uri = params.get("uri")
        if not isinstance(uri, str) or uri not in self._bounds:
            return payload
        version, widths = self._bounds[uri]
        if params.get("version") not in (None, version):
            return payload
        diagnostics = require_json_array(params["diagnostics"])
        params["diagnostics"] = [
            item for item in diagnostics
            if isinstance(item, dict) and _inside_source(item, widths)
        ]
        frame["params"] = params
        return json.dumps(frame, ensure_ascii=False)


def _inside_source(item: JsonObject, widths: list[int]) -> bool:
    span = require_json_object(item["range"])
    for key in ("start", "end"):
        point = require_json_object(span[key])
        line, column = point.get("line"), point.get("character")
        if not isinstance(line, int) or not isinstance(column, int):
            raise ValueError("LSP position requires line and character")
        if not 0 <= line < len(widths) or not 0 <= column <= widths[line]:
            return False
    return True


def main() -> None:
    session_id, root, command, language = bridge_invocation(sys.argv)
    asyncio.run(_run_bridge(session_id, root, command, language))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        _ = sys.stderr.write(f"code_lsp.bridge_failed: {exc}\n")
        raise
