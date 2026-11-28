"""LiveKit public URL host-aware для multi-brand apex."""

from __future__ import annotations

import pytest

from apps.sync.services.livekit_client import livekit_public_url
from core.config import get_settings
from core.context import clear_context, set_context
from core.models.context_models import Context
from core.models.identity_models import User


@pytest.mark.parametrize(
    "host,expected_url",
    [
        ("linnex.io", "wss://livekit.linnex.io"),
        ("linnex.io", "wss://livekit.linnex.io"),
        ("acme.linnex.io", "wss://livekit.linnex.io"),
    ],
)
def test_livekit_public_url_from_context_host(host: str, expected_url: str) -> None:
    set_context(
        Context(
            user=User(user_id="livekit_brand_user", name="LiveKit Brand User"),
            host=host,
            session_id="test_session",
            channel="test",
            metadata={},
        )
    )
    try:
        assert livekit_public_url(get_settings().calls) == expected_url
    finally:
        clear_context()


@pytest.mark.parametrize(
    "host",
    [
        "ui-gw0.localhost:9005",
        "acme.lvh.me:9005",
        "127.0.0.1:9005",
    ],
)
def test_livekit_public_url_local_host_uses_configured(host: str) -> None:
    """Локальный хост: livekit.<apex> не существует, URL берётся из calls.livekit_*."""
    settings = get_settings()
    configured = settings.calls.livekit_public_url or settings.calls.livekit_url
    set_context(
        Context(
            user=User(user_id="livekit_brand_user", name="LiveKit Brand User"),
            host=host,
            session_id="test_session",
            channel="test",
            metadata={},
        )
    )
    try:
        assert livekit_public_url(settings.calls) == str(configured).strip()
    finally:
        clear_context()


def test_livekit_public_url_unknown_host_uses_configured() -> None:
    settings = get_settings()
    configured = settings.calls.livekit_public_url or settings.calls.livekit_url
    set_context(
        Context(
            user=User(user_id="livekit_brand_user", name="LiveKit Brand User"),
            host="evil.example.com",
            session_id="test_session",
            channel="test",
            metadata={},
        )
    )
    try:
        assert livekit_public_url(settings.calls) == str(configured).strip()
    finally:
        clear_context()
