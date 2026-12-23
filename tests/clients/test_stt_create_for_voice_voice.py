"""Unit: `STTClientFactory.create_for_voice` с tier model и company billing."""

from __future__ import annotations

import pytest

from core.clients.stt_client import OpenAICompatibleSTTClient, STTClientFactory
from core.config.models import (
    CloudRuSTTConfig,
    STTProvidersConfig,
)

pytestmark = pytest.mark.timeout(15)
def test_create_for_voice_cloud_ru_uses_resolved_model_when_set() -> None:
    cfg = STTProvidersConfig(
        cloud_ru=CloudRuSTTConfig(
            enabled=True,
            api_key="dep-key",
            base_url="http://example.invalid/v1/audio/transcriptions",
            model="openai/whisper-large-v3",
            response_format="text",
            temperature=0.5,
            language="ru",
            timeout=60.0,
        ),
    )
    client = STTClientFactory.create_for_voice(
        cfg=cfg,
        provider_name="cloud_ru",
        model="tier-model-override",
        default_language="en",
        timeout_s=25.0,
        byok=False,
    )
    assert isinstance(client, OpenAICompatibleSTTClient)
    assert client._model == "tier-model-override"
    assert client._default_language == "en"
    assert client._timeout == 25.0


def test_create_for_voice_cloud_ru_falls_back_to_backend_model() -> None:
    cfg = STTProvidersConfig(
        cloud_ru=CloudRuSTTConfig(
            enabled=True,
            api_key="dep-key",
            base_url="http://example.invalid/v1/audio/transcriptions",
            model="openai/whisper-large-v3",
            response_format="text",
            temperature=0.5,
            language="ru",
            timeout=60.0,
        ),
    )
    client = STTClientFactory.create_for_voice(
        cfg=cfg,
        provider_name="cloud_ru",
        model=None,
        default_language="ru",
        timeout_s=None,
        byok=False,
    )
    assert isinstance(client, OpenAICompatibleSTTClient)
    assert client._model == "openai/whisper-large-v3"


def test_create_for_voice_cloud_ru_keeps_only_key_ownership() -> None:
    cfg = STTProvidersConfig(
        cloud_ru=CloudRuSTTConfig(
            enabled=True,
            api_key="dep-key",
            base_url="http://example.invalid/v1/audio/transcriptions",
            model="openai/whisper-large-v3",
            response_format="text",
            temperature=0.5,
            language="ru",
            timeout=60.0,
        ),
    )
    client = STTClientFactory.create_for_voice(
        cfg=cfg,
        provider_name="cloud_ru",
        model=None,
        default_language="ru",
        timeout_s=None,
        byok=True,
    )
    assert isinstance(client, OpenAICompatibleSTTClient)
    assert client._byok is True
    assert "company-key" not in vars(client).values()
