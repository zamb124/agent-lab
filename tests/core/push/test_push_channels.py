"""PushChannels ставится процессом. Пустые ключи не создают канал."""

from __future__ import annotations

import pytest

from core.config.models import PushConfig
from core.push.channels import (
    PushChannels,
    get_push_channels,
    install_push_channels,
    reset_push_channels,
    web_push_from_config,
)
from core.push.service import WebPushService


def test_web_push_absent_when_disabled() -> None:
    assert web_push_from_config(PushConfig()) is None


def test_web_push_rejects_enabled_without_keys() -> None:
    with pytest.raises(
        ValueError,
        match="push.enabled=true requires push.vapid_private_key and push.vapid_public_key",
    ):
        _ = web_push_from_config(PushConfig(enabled=True))
    with pytest.raises(
        ValueError,
        match="push.enabled=true requires push.vapid_private_key and push.vapid_public_key",
    ):
        _ = web_push_from_config(
            PushConfig(enabled=True, vapid_private_key="private", vapid_public_key="   ")
        )
    with pytest.raises(
        ValueError,
        match="push.enabled=true requires push.vapid_private_key and push.vapid_public_key",
    ):
        _ = web_push_from_config(
            PushConfig(enabled=True, vapid_private_key=None, vapid_public_key="public")
        )


def test_web_push_service_rejects_blank_email() -> None:
    with pytest.raises(ValueError, match="vapid_email"):
        _ = WebPushService(
            vapid_private_key="private",
            vapid_public_key="public",
            vapid_email="   ",
        )


def test_web_push_from_config_keeps_keys() -> None:
    service = web_push_from_config(
        PushConfig(
            enabled=True,
            vapid_private_key="private-key",
            vapid_public_key="public-key",
            vapid_email="push@example.com",
        )
    )
    assert service is not None
    assert service.vapid_private_key == "private-key"
    assert service.vapid_public_key == "public-key"
    assert service.vapid_claims == {"sub": "mailto:push@example.com"}


@pytest.mark.asyncio
async def test_push_channels_stack_restores_outer() -> None:
    outer = get_push_channels()
    inner = PushChannels(web_push=None, apns_push=None, fcm_push=None)
    install_push_channels(inner)
    try:
        assert get_push_channels() is inner
        assert inner.any_configured() is False
    finally:
        reset_push_channels()
    assert get_push_channels() is outer


@pytest.mark.asyncio
async def test_push_channels_require_and_reset_are_balanced() -> None:
    saved: list[PushChannels] = []
    while True:
        try:
            current = get_push_channels()
        except RuntimeError as exc:
            if "is not installed" not in str(exc):
                raise
            break
        saved.append(current)
        reset_push_channels()
    if not saved:
        raise AssertionError("push channels were not installed")
    try:
        with pytest.raises(RuntimeError, match="PushChannels is not installed"):
            _ = get_push_channels()
        with pytest.raises(RuntimeError, match="install has no matching reset"):
            reset_push_channels()
    finally:
        for channels in reversed(saved):
            install_push_channels(channels)
    assert get_push_channels() is saved[-1]
