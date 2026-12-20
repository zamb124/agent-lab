"""Best-effort offline preview for public assets shipped with the service."""

import asyncio
import base64
import json
from collections.abc import Mapping
from functools import lru_cache
from io import BytesIO
from urllib.parse import urlsplit

from PIL import Image, ImageOps

from core.config.loader import get_project_root
from core.files.image_variants.render import to_rgb
from core.files.reader.vision import is_animated_image
from core.push.presentation import public_image

_PUBLIC = "/static/core/"


@lru_cache(maxsize=64)
def _thumbnail(image: str) -> str | None:
    # Never fetch a URL or open an arbitrary file on behalf of a publisher.
    if public_image(image) is None:
        return None
    try:
        root = get_project_root() / "core/frontend/static"
        asset = urlsplit(image).path
        if not asset.startswith(_PUBLIC):
            return None
        relative = asset.removeprefix(_PUBLIC)
        path = (root / relative).resolve(strict=True)
        if not path.is_relative_to(root) or relative.startswith("lib/") or path.stat().st_size > 1_048_576:
            return None
        with Image.open(path, formats=("PNG", "JPEG")) as source:
            if max(source.size) > 2048 or is_animated_image(source):
                return None
            if source.format != ("PNG" if image.endswith(".png") else "JPEG"):
                return None
            rgb = to_rgb(ImageOps.exif_transpose(source))
            rgb.info.clear()
            for size in (96, 64, 40):
                rgb.thumbnail((size, size), Image.Resampling.LANCZOS)
                buffer = BytesIO()
                rgb.save(buffer, "JPEG", quality=75, optimize=True)
                if buffer.tell() <= 1536:
                    return base64.b64encode(buffer.getvalue()).decode("ascii")
    except (OSError, ValueError, Image.DecompressionBombError):
        return None
    return None


async def inline_preview(data: Mapping[str, object]) -> str | None:
    """Reserve space for the provider envelope and never truncate the original alert."""
    image = data.get("image")
    if not isinstance(image, str):
        return None
    preview = await asyncio.to_thread(_thumbnail, image)
    if preview and len(json.dumps({**data, "preview_jpeg": preview}, ensure_ascii=False).encode()) <= 3800:
        return preview
    return None
