"""Chunked Files API: init, parts, complete."""

from __future__ import annotations

import asyncio
import hashlib
import mimetypes
from contextlib import suppress
from pathlib import Path

from platform_sdk.errors import parse
from platform_sdk.http import PlatformClient
from platform_sdk.json_types import JsonObject
from platform_sdk.wire import FileRef, UploadConfig, UploadInit, dump


async def upload_file(
    client: PlatformClient,
    path: Path,
    *,
    segment: str,
    spec: JsonObject,
) -> JsonObject:
    size = path.stat().st_size
    if size == 0:
        raise ValueError(f"{path} is empty")
    content_type = mimetypes.guess_type(path.name)[0]
    if content_type is None:
        content_type = "application/octet-stream"
    prefix = f"/{segment}/api/v1/files"
    config = parse(
        UploadConfig,
        await client.request("GET", f"{prefix}/upload-config", retry=True),
        "upload-config",
    )
    with path.open("rb") as source:
        digest = (await asyncio.to_thread(hashlib.file_digest, source, "sha256")).hexdigest()
    initiated = parse(
        UploadInit,
        await client.request(
            "POST",
            f"{prefix}/uploads",
            json_body={
                "spec": spec,
                "original_name": path.name,
                "content_type": content_type,
                "file_size": size,
                "content_sha256_hex": digest,
            },
        ),
        "upload-init",
    )
    upload_id = initiated.upload_id
    chunk_size = config.chunk_size_bytes
    resource = f"{prefix}/uploads/{upload_id}"
    sent = hashlib.sha256()
    try:
        with path.open("rb") as source:
            for part, offset in enumerate(range(0, size, chunk_size), start=1):
                expected = min(chunk_size, size - offset)
                piece = await asyncio.to_thread(source.read, expected)
                if len(piece) != expected:
                    raise ValueError(f"{path} changed during upload")
                sent.update(piece)
                await client.request(
                    "PUT",
                    f"{resource}/parts/{part}",
                    content=piece,
                    headers={"Content-Type": "application/octet-stream"},
                )
            if source.read(1) or sent.hexdigest() != digest:
                raise ValueError(f"{path} changed during upload")
    except (Exception, asyncio.CancelledError):
        with suppress(Exception):
            await client.request("DELETE", resource)
        raise
    completed = parse(
        FileRef,
        await client.request("POST", f"{resource}/complete"),
        "upload-complete",
    )
    return dump(completed)
