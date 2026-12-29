"""One private llama.cpp process per verified GGUF placement."""

import subprocess
import tempfile
import time
from pathlib import Path

import httpx2
from fastapi import Response

from apps.inference.artifacts import gguf_file
from apps.inference.scheduler import DeviceStream, Overloaded, check_cancelled
from core.ai.inference_contracts import CHAT_PARAMETERS
from core.config.models import InferenceChatModelEntry
from core.types import JsonObject, JsonValue, parse_json_object
from core.utils.process_env import child_process_env


def _strict_schema(value: JsonValue) -> JsonValue:
    """Constrain named records for llama.cpp grammar. Keep open dictionaries such as attributes."""
    if not isinstance(value, dict):
        return value
    schema = value.copy()
    if schema.get("properties") and schema.get("additionalProperties") is True:
        schema["additionalProperties"] = False
    for key in ("properties", "$defs", "definitions"):
        fields = schema.get(key)
        if isinstance(fields, dict):
            # Router canonicalizes JSON keys. Restore the authored order for a grammar
            # that generates fields in sequence (identity before free-form attributes).
            required = schema.get("required") if key == "properties" else None
            names = [name for name in required if isinstance(name, str) and name in fields] if isinstance(required, list) else []
            schema[key] = {name: _strict_schema(fields[name]) for name in dict.fromkeys([*names, *fields])}
    for key in ("anyOf", "oneOf", "allOf"):
        choices = schema.get(key)
        if isinstance(choices, list):
            schema[key] = [_strict_schema(choice) for choice in choices]
    if "items" in schema:
        schema["items"] = _strict_schema(schema["items"])
    return schema


def chat_request(entry: InferenceChatModelEntry, payload: JsonObject) -> JsonObject:
    """Only OpenAI text input crosses the boundary. Never forward native server switches."""
    messages = payload.get("messages")
    if not isinstance(messages, list) or not messages:
        raise ValueError("Missing chat messages")
    for message in messages:
        if not isinstance(message, dict) or message.get("role") not in ("system", "developer", "user", "assistant", "tool"):
            raise ValueError("Invalid chat role")
        if message.keys() - {"role", "content", "name", "tool_calls", "tool_call_id", "reasoning_content"}:
            raise ValueError("Unsupported chat message")
        content = message.get("content")
        if isinstance(content, list):
            if not all(isinstance(part, dict) and part.get("type") == "text"
                       and isinstance(part.get("text"), str) and part.keys() == {"type", "text"} for part in content):
                raise ValueError("Only text content is supported")
        elif not isinstance(content, str) and not (content is None and message.get("tool_calls")):
            raise ValueError("Invalid chat content")
    structured = payload.get("response_format") or payload.get("tools")
    default_limit = entry.max_tokens if structured else min(256, entry.max_tokens)
    limit = payload.get("max_tokens", default_limit)
    if type(limit) is not int or not 0 < limit <= entry.max_tokens:
        raise ValueError("Invalid chat output limit")
    streaming = payload.get("stream") is True
    body: JsonObject = {key: payload[key] for key in CHAT_PARAMETERS if key in payload}
    body.update(model=entry.api_model_id, messages=messages, max_tokens=limit, stream=streaming, cache_prompt=False)
    fmt = body.get("response_format")
    if isinstance(fmt, dict) and fmt.get("type") == "json_schema":
        spec = fmt.get("json_schema")
        if isinstance(spec, dict) and spec.get("strict") is True and "schema" in spec:
            body["response_format"] = {**fmt, "json_schema": {**spec, "schema": _strict_schema(spec["schema"])}}
            _ = body.setdefault("seed", 42)
    if streaming:
        body["stream_options"] = {"include_usage": True}
    return body


class ChatContextExceeded(ValueError):
    """The loaded tokenizer rejected this packet before generation."""


def check_chat_budget(client: httpx2.Client, body: JsonObject, context_length: int) -> None:
    """Use the loaded server's template and tokenizer on the exact generation request."""
    rendered = client.post("/apply-template", json=body)
    if rendered.is_client_error:
        raise ValueError("Invalid chat template input")
    _ = rendered.raise_for_status()
    prompt = parse_json_object(rendered.content, "apply-template").get("prompt")
    if not isinstance(prompt, str):
        raise Overloaded
    check_cancelled()
    encoded = client.post("/tokenize", json={"content": prompt, "add_special": True, "parse_special": True})
    _ = encoded.raise_for_status()
    tokens = parse_json_object(encoded.content, "tokenize").get("tokens")
    reserve = body["max_tokens"]
    if not isinstance(tokens, list) or type(reserve) is not int:
        raise Overloaded
    if len(tokens) + reserve > context_length:
        raise ChatContextExceeded("Chat input and requested output exceed model context length")


def chat_capacity(entry: InferenceChatModelEntry) -> list[str]:
    """The catalog publishes a per-request window. The process allocates a shared total."""
    return [
        "--ctx-size", str(entry.context_length * entry.parallel_slots),
        "--parallel", str(entry.parallel_slots), "--cont-batching",
        "--batch-size", str(min(1024, 256 * entry.parallel_slots)), "--ubatch-size", "128",
    ]


def verify_chat_capacity(entry: InferenceChatModelEntry, props: JsonObject) -> None:
    settings = props.get("default_generation_settings")
    window = settings.get("n_ctx") if isinstance(settings, dict) else None
    slots = props.get("total_slots")
    if type(slots) is not int or slots != entry.parallel_slots or type(window) is not int or window < entry.context_length:
        raise Overloaded("Incompatible llama-server slot capacity")


class LocalChatEngine:
    def __init__(self, entry: InferenceChatModelEntry, device: str, *, timeout: float) -> None:
        self.entry: InferenceChatModelEntry = entry
        weights = gguf_file(entry)
        self.directory: tempfile.TemporaryDirectory[str] = tempfile.TemporaryDirectory(prefix="inference-", dir="/tmp")
        socket = str(Path(self.directory.name) / "chat.sock")
        self.client: httpx2.Client = httpx2.Client(
            transport=httpx2.HTTPTransport(uds=socket, trust_env=False), base_url="http://localhost",
            trust_env=False, timeout=timeout,
        )
        self.process: subprocess.Popen[bytes] | None = None
        try:
            self.process = subprocess.Popen(
                [
                    "llama-server", "--model", str(weights), "--alias", entry.api_model_id, "--host", socket,
                    *chat_capacity(entry), "--threads", "2", "--threads-batch", "2",
                    *(["--device", "CUDA0"] if device.startswith("cuda") else []),
                    "--n-gpu-layers", "0" if device == "cpu" else "all", "--fit", "off", "--flash-attn", "on",
                    "--jinja", "--reasoning", "off", "--no-context-shift", "--no-cache-prompt", "--cache-ram", "0",
                    "--offline", "--no-webui", "--no-agent", "--no-slots", "--metrics", "--log-disable",
                ],
                cwd=self.directory.name, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                env={
                    key: value for key, value in child_process_env().items()
                    if key in ("PATH", "LD_LIBRARY_PATH", "CUDA_VISIBLE_DEVICES")
                },
            )
            deadline = time.monotonic() + min(timeout, 180)
            while self.alive and time.monotonic() < deadline:
                check_cancelled()
                try:
                    if self.client.get("/health", timeout=1).is_success:
                        props = self.client.get("/props", timeout=2)
                        if not props.is_success:
                            raise Overloaded
                        verify_chat_capacity(entry, parse_json_object(props.content, "llama.props"))
                        return
                except httpx2.TransportError as exc:
                    # The socket is created during startup. Stop retrying when the process exits.
                    if not self.alive or time.monotonic() >= deadline:
                        raise Overloaded from exc
                time.sleep(0.2)
            raise Overloaded
        except BaseException:
            self.close()
            raise

    @property
    def alive(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def close(self) -> None:
        if self.process is not None and self.alive:
            self.process.terminate()
            try:
                _ = self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                _ = self.process.wait()
        self.client.close()
        self.directory.cleanup()

    def complete(self, payload: JsonObject) -> Response:
        body = chat_request(self.entry, payload)
        if not self.alive:
            raise Overloaded
        try:
            check_chat_budget(self.client, body, self.entry.context_length)
            check_cancelled()
            request = self.client.build_request("POST", "/v1/chat/completions", json=body)
            response = self.client.send(request, stream=True)
            if response.is_success and body["stream"] and response.headers.get("content-type", "").startswith("text/event-stream"):
                return DeviceStream(response.iter_bytes(), response.close)
            try:
                if response.is_client_error:
                    raise ValueError("Invalid chat input")
                if not response.is_success or body["stream"]:
                    raise Overloaded
                return Response(response.read(), media_type="application/json")
            finally:
                response.close()
        except ChatContextExceeded:
            return Response(
                content=b'{"error":{"code":"context_length_exceeded"}}', status_code=422, media_type="application/json",
            )
        except httpx2.HTTPError as exc:
            raise Overloaded from exc
