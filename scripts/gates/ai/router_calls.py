"""Shared classification of model calls for the Flows and platform checks."""

import ast


def model_turn(node: ast.Call) -> str | None:
    if not isinstance(node.func, ast.Attribute):
        return None
    receiver = node.func.value
    method = node.func.attr
    if method == "chat":
        return method
    if method in {"generate", "edit"}:
        spec = node.args[0] if node.args else next((k.value for k in node.keywords if k.arg == "spec"), None)
        for obj in (receiver, spec):
            if isinstance(obj, ast.Call):
                constructor = obj.func
                if isinstance(constructor, ast.Attribute) and constructor.attr == "model_validate":
                    constructor = constructor.value
                if isinstance(constructor, ast.Name) and constructor.id in {"ImageGenClient", "ImageGenSpec"}:
                    return method
        return None
    if method not in {"stream", "invoke"}:
        return None
    if isinstance(receiver, ast.Call):
        factory = receiver.func
        if isinstance(factory, ast.Attribute) and factory.attr in {
            "client_from_ai_model", "client_from_call_config", "vision_client",
        }:
            return method
    name = receiver.id if isinstance(receiver, ast.Name) else receiver.attr if isinstance(receiver, ast.Attribute) else ""
    if name in {"llm", "llm_client"} or name.endswith("_llm"):
        return method
    if method == "stream" and any(k.arg == "messages" for k in node.keywords):
        return method
    return None


def turn_argument(method: str) -> str:
    return "turn" if method in {"edit", "generate"} else "flow_turn"


def turn_error(node: ast.Call) -> str | None:
    method = model_turn(node)
    if method == "invoke":
        return "use signed chat for model requests"
    if method and not any(k.arg == turn_argument(method) and not isinstance(k.value, ast.Constant) for k in node.keywords):
        return "model calls require an explicit Router turn"
    return None
