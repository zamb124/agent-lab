"""Print the current Python Router consumer inventory as CSV, without request arguments."""

import ast
import csv
import sys
from collections.abc import Iterator
from typing import NamedTuple, get_args

from core.ai.inference_contracts import Method, Purpose
from scripts.gates.ai.router_calls import model_turn, turn_argument, turn_error
from scripts.gates.kit import REPO_ROOT, source_files

_METHODS = frozenset((*get_args(Method.__value__), "images/generations", "images/edits", "generateContent"))
_PURPOSES = frozenset(get_args(Purpose.__value__))
_SELECT = {
    "resolve_ai_model", "resolve_vision_ai_model", "resolve_effective_llm_config_for_node", "resolve_rag_provider_bundle",
    "client_from_ai_model", "client_from_call_config", "client_for_route", "vision_client",
    "create_embedding_client_from_runtime", "create_embedding_client_from_ai_model",
    "create_voice_stt_client", "create_voice_tts_client", "create_voice_tts_streamer", "create_voice_vad_client",
}
_USE = {
    "transcribe_incoming_audio_files", "transcribe_audio_bytes", "transcribe_audio", "synthesize_speech_audio",
    "synthesize_chunk", "synthesize", "detect_speech_prob", "generate_embedding", "generate_embeddings", "rerank_scores",
}
_GUEST = {"issue_public_embed_session", "public_embed_execution", "current_public_embed"}


class Site(NamedTuple):
    path: str
    line: int
    caller: str
    stage: str
    operation: str
    context: str


def _literal(value: ast.expr | None, allowed: frozenset[str]) -> str:
    if isinstance(value, ast.Constant) and isinstance(value.value, str) and value.value in allowed:
        return value.value
    return "dynamic"


def _classify(node: ast.Call, names: dict[str, str]) -> tuple[str, str, str] | None:
    expr, args = node.func, node.args
    if isinstance(expr, ast.Name) and names.get(expr.id) == "functools.partial" and args:
        expr, args = args[0], args[1:]
    if not isinstance(expr, (ast.Name, ast.Attribute)):
        return None
    name = expr.id if isinstance(expr, ast.Name) else expr.attr
    source = names.get(name, name) if isinstance(expr, ast.Name) else name
    if isinstance(expr, ast.Attribute) and isinstance(expr.value, ast.Name):
        source = names.get(expr.value.id, expr.value.id) + "." + name
    kwargs = {k.arg: k.value for k in node.keywords if k.arg}
    if source == "core.ai.inference.invoke":
        method = _literal(args[0] if args else kwargs.get("method"), _METHODS)
        purpose = _literal(kwargs["purpose"], _PURPOSES) if "purpose" in kwargs else "execute"
        return "intent", method, purpose
    if source == "core.ai.inference.VadStream":
        return "intent", "audio/vad/stream", "execute"
    if source == "core.ai.inference.rerank_scope":
        return "intent", "rerank", "cache"
    if source.startswith("core.ai.router_flow.ProxyTurn."):
        return "authority", name, "proxy"
    if source == "core.ai.router_flow.FlowTurn" or name in {"scheduled_turn", "require_scheduled_turn"}:
        return "authority", name, "flow"
    if name == "authorize" and {"model", "provider", "endpoint"} <= kwargs.keys():
        return "sign", _literal(kwargs["method"], _METHODS) if "method" in kwargs else "chat/completions", "turn"
    if method := model_turn(node):
        return "request", method, "missing" if turn_error(node) else turn_argument(method)
    symbol = source.rsplit(".", 1)[-1]
    if symbol in _GUEST:
        return "session", symbol, "public_embed"
    if symbol in _SELECT:
        return "selection", symbol, ""
    if symbol in _USE:
        return "request", symbol, "client"
    return None


def collect(path: str, tree: ast.Module) -> Iterator[Site]:
    names: dict[str, str] = {"invoke": "core.ai.inference.invoke"} if path == "core/ai/inference.py" else {}
    for item in ast.walk(tree):
        if isinstance(item, ast.ImportFrom) and item.module:
            for alias in item.names:
                names[alias.asname or alias.name] = f"{item.module}.{alias.name}"
        elif isinstance(item, ast.Import):
            for alias in item.names:
                if alias.asname:
                    names[alias.asname] = alias.name

    def visit(node: ast.AST, owner: str) -> Iterator[Site]:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            owner = f"{owner}.{node.name}" if owner else node.name
        if isinstance(node, ast.Call) and (call := _classify(node, names)):
            yield Site(path, node.lineno, owner, *call)
        for child in ast.iter_child_nodes(node):
            yield from visit(child, owner)

    yield from visit(tree, "")


def main() -> None:
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(Site._fields)
    paths = source_files(("apps", "core", "scripts"), {".py"}, exclude=frozenset({"build", "dist", "target", "vendor"}))
    for path in sorted(paths):
        source = path.read_text(encoding="utf-8")
        rel = path.relative_to(REPO_ROOT).as_posix()
        writer.writerows(sorted(collect(rel, ast.parse(source, filename=rel))))


if __name__ == "__main__":
    main()
