"""Bounded stateful Silero sessions. One outstanding 32 ms frame per connection."""

import asyncio
import math
import struct

import torch
from fastapi import WebSocket, WebSocketDisconnect

from apps.inference.http import authorize
from apps.inference.runtime import Runtime
from apps.inference.vad.engines import LocalVADEngine
from core.errors.boundary import PlatformAccessDeniedError
from core.models.inference_model import InferenceModel


async def serve_vad(socket: WebSocket, runtime: Runtime) -> None:
    try:
        permit = authorize(socket.headers, "audio/vad/stream", runtime, "application/octet-stream", b"")
    except PlatformAccessDeniedError:
        await socket.close(code=1008)
        return
    name = permit.intent.model
    row = await InferenceModel.by_api_model_id(name)
    key = runtime.profiles.get((name, permit.generation))
    resident = runtime.residents.get(key) if key is not None else None
    if (row is None or row.kind != "vad" or not row.routable or row.generation != permit.generation
            or row.artifact_revision != permit.revision or permit.intent.purpose != "execute"
            or resident is None or not isinstance(resident.engine, LocalVADEngine)
            or sum(runtime.sessions.values()) >= runtime.cfg.queue_capacity):
        await socket.close(code=1013)
        return
    runtime.sessions[name] = runtime.sessions.get(name, 0) + 1
    try:
        model = resident.engine.create_stream_detector()
        await socket.accept()
        index = 0
        rate = None
        while True:
            packet = await asyncio.wait_for(socket.receive_bytes(), timeout=60)
            if len(packet) not in (521, 1033):
                break
            sequence, reset = struct.unpack_from(">QB", packet)
            current_rate = 16000 if len(packet) == 1033 else 8000
            if sequence != index or reset > 1 or (rate is not None and rate != current_rate):
                break
            rate = current_rate
            if reset:
                model.reset_states()
            samples = torch.frombuffer(bytearray(packet[9:]), dtype=torch.int16).float().div_(32768)
            value = float((await asyncio.to_thread(model, samples, rate)).item())
            if not math.isfinite(value) or not 0 <= value <= 1:
                break
            await socket.send_bytes(struct.pack(">Qf", sequence, value))
            index += 1
        await socket.close(code=1008)
    except WebSocketDisconnect:
        return
    except TimeoutError:
        await socket.close(code=1001)
    finally:
        runtime.sessions[name] -= 1
        if runtime.sessions[name] == 0:
            del runtime.sessions[name]
