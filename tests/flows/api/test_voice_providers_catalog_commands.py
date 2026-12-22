"""Prod-like: каталог провайдеров речи — REST и `op_*` один handler."""

from __future__ import annotations

import pytest
from httpx2 import AsyncClient

from apps.voice.di import VoiceDi
from core.di import require_di
from core.models.voice_providers_catalog import VoiceProvidersCatalogPayload
from core.voice.operations import op_voice_providers_catalog
from tests.fixtures.auth import system_scope

pytestmark = [pytest.mark.asyncio, pytest.mark.timeout(60)]


async def test_flows_voice_providers_catalog_rest_match_op(
    client: AsyncClient,
    system_user_id: str,
    auth_headers_system: dict[str, str],
    di,
) -> None:
    http = await client.get(
        "/flows/api/v1/voice-providers/catalog",
        headers=auth_headers_system,
    )
    assert http.status_code == 200, http.text
    with system_scope(system_user_id) as user:
        op_result = await op_voice_providers_catalog(
            VoiceProvidersCatalogPayload(),
            user=user,
            di=di,
        )
    assert http.json() == op_result.model_dump(mode="json")


async def test_voice_providers_catalog_rest_match_op(
    voice_client: AsyncClient,
    voice_app: object,
    system_user_id: str,
    auth_headers_system: dict[str, str],
) -> None:
    di = require_di(voice_app, VoiceDi)
    http = await voice_client.get(
        "/voice/api/v1/voice-providers/catalog",
        headers=auth_headers_system,
    )
    assert http.status_code == 200, http.text
    with system_scope(system_user_id) as user:
        op_result = await op_voice_providers_catalog(
            VoiceProvidersCatalogPayload(),
            user=user,
            di=di,
        )
    assert http.json() == op_result.model_dump(mode="json")
