from __future__ import annotations

import tempfile
from pathlib import Path

from core.files.file_ref import FileRef


def bytes_file_ref(raw: bytes, name: str, content_type: str) -> FileRef:
    path = Path(tempfile.mkdtemp()) / name
    _ = path.write_bytes(raw)
    return FileRef(
        original_name=name,
        url=str(path),
        content_type=content_type,
        file_size=len(raw),
    )
