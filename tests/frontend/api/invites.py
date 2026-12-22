from __future__ import annotations

from urllib.parse import urlparse


async def resolve_invite_jwt(frontend_di, invite_url: str) -> str:
    code = invite_code(invite_url)
    raw = await frontend_di.short_link_service.get_invite_jwt_by_code(code)
    if raw is None:
        raise ValueError("JWT не найден по короткому коду")
    return raw


def invite_code(invite_url: str) -> str:
    parsed = urlparse(invite_url)
    path = parsed.path or ""
    if not path.startswith("/l/"):
        raise ValueError(f"Ожидался путь /l/{{code}} в invite_url: {invite_url}")
    segments = [s for s in path.split("/") if s]
    if len(segments) < 2 or segments[0] != "l":
        raise ValueError(f"Некорректный путь короткой ссылки: {path}")
    return segments[1]
