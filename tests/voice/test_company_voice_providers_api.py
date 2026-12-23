"""Company speech profiles. Each writer owns a private company and its HTTP session."""

from __future__ import annotations

import pytest
from httpx2 import AsyncClient

from apps.frontend.di import FrontendDi
from apps.voice.api.company_voice_providers import CompanyVoiceProvidersResponse
from core.types import JsonObject, JsonValue, parse_json_object
from tests.fixtures.auth import seed_principal


@pytest.fixture
async def profile_url(voice_client: AsyncClient, frontend_di: FrontendDi, unique_id: str) -> str:
    owner = await seed_principal(frontend_di, unique_id=unique_id)
    voice_client.headers.update(owner.headers)
    return f"/voice/api/v1/companies/{owner.company_id}/voice-providers"


def _inference(model: str | None = None) -> JsonObject:
    return {
        "provider": "inference", "model": model, "voice": None,
        "language": None, "sample_rate": None, "response_format": None,
    }


async def test_company_voice_providers_put_inference_null_model_accepted(
    voice_client: AsyncClient, profile_url: str,
) -> None:
    response = await voice_client.put(f"{profile_url}/stt", json=_inference())
    assert response.status_code == 200, response.text
    body = parse_json_object(response.text, "voice response")
    assert body["kind"] == "stt"
    assert body["provider"] == "inference"
    assert body["model"] is None

    listed = await voice_client.get(profile_url)
    assert listed.status_code == 200
    profiles = CompanyVoiceProvidersResponse.model_validate_json(listed.content)
    stt, = [item for item in profiles.items if item.kind == "stt"]
    assert stt.provider == "inference"
    assert stt.model is None


@pytest.mark.parametrize("host", [None, "linnex.io"], ids=["default", "linnex"])
async def test_company_voice_providers_put_inference_unknown_model_rejected(
    voice_client: AsyncClient, profile_url: str, host: str | None,
) -> None:
    model = "totally-not-a-real-model-id"
    response = await voice_client.put(
        f"{profile_url}/stt", headers={"Host": host} if host else {}, json=_inference(model),
    )
    assert response.status_code == 400, response.text
    detail = parse_json_object(response.text, "invalid model")["detail"]
    assert isinstance(detail, str)
    assert "Linnex Voice" in detail
    assert "Humanitec" not in detail
    assert "inference" not in detail.lower()
    assert model in detail


async def test_company_voice_providers_delete_clears_override(
    voice_client: AsyncClient, profile_url: str,
) -> None:
    url = f"{profile_url}/tts"
    created = await voice_client.put(url, json=_inference())
    assert created.status_code == 200, created.text
    deleted = await voice_client.delete(url)
    assert deleted.status_code == 200, deleted.text
    listed = await voice_client.get(profile_url)
    assert listed.status_code == 200
    profiles = CompanyVoiceProvidersResponse.model_validate_json(listed.content)
    assert all(item.kind != "tts" for item in profiles.items)


@pytest.mark.parametrize("method", ["PUT", "DELETE"])
async def test_company_voice_providers_vad_rejected(
    voice_client: AsyncClient, profile_url: str, method: str,
) -> None:
    response = await voice_client.request(
        method, f"{profile_url}/vad", json=_inference() if method == "PUT" else None,
    )
    assert response.status_code == 410
    body = parse_json_object(response.text, "voice response")
    assert body["error_code"] == "gone"
    assert body["detail"] == "Configure VAD in AI settings."


@pytest.mark.parametrize("kind", ["stt", "tts"])
async def test_provider_change_preserves_only_matching_credentials(
    voice_client: AsyncClient, profile_url: str, kind: str, unique_id: str
) -> None:
    url = f"{profile_url}/{kind}"
    key = f"test-{unique_id}"

    async def put(provider: str, status: int = 200, **options: JsonValue) -> JsonObject:
        response = await voice_client.put(
            url, json={"provider": provider, **options}
        )
        assert key not in response.text
        assert response.status_code == status, response.text
        return parse_json_object(response.text, "voice profile")

    try:
        saved = await put("cloud_ru", secrets={"api_key": key})
        assert saved["secrets_meta"] == {"api_key_set": True}
        for provider in ("sber", "yandex"):
            _ = await put(provider, 400)
        _ = await put("inference", 400, secrets={"api_key": key})
        _ = await put("cloud_ru", 400, secrets={"folder_id": "unknown"})
        changed = await put("cloud_ru", language="en")
        assert changed["secrets_meta"] == {"api_key_set": True}
        local = await put("inference")
        assert local["secrets_meta"] is None
        restored = await put("cloud_ru")
        assert restored["secrets_meta"] == {"api_key_set": False}
    finally:
        _ = await voice_client.delete(url)


async def test_company_speech_connections_are_scoped_to_the_role(
    voice_client: AsyncClient, profile_url: str,
) -> None:
    from core.ai.company_settings import CompanyAIProviders, encrypt_secret
    from core.models.identity_models import Company

    company = await Company.get(profile_url.split("/")[-2])
    assert company
    profile = CompanyAIProviders.model_validate({
        "custom_providers": [{
            "id": "lab", "label": "Lab", "base_url": "https://example.test/v1",
            "api_key_encrypted": encrypt_secret("private-key"),
            "capabilities": ["voice_tts"], "model_by_capability": {"voice_tts": "voice-a"},
        }],
    })
    await company.replace_ai_providers(profile.to_metadata_dict())
    listed = await voice_client.get(profile_url)
    assert listed.status_code == 200
    assert listed.json()["connections"] == [
        {"provider": "custom:lab", "label": "Lab", "kind": "tts", "model": "voice-a"},
    ]
    for kind, data in (
        ("stt", {"provider": "custom:lab"}),
        ("tts", {"provider": "custom:unknown"}),
        ("tts", {"provider": "custom:lab", "secrets": {"api_key": "wrong-key"}}),
    ):
        rejected = await voice_client.put(f"{profile_url}/{kind}", json=data)
        assert rejected.status_code == 400
        assert "wrong-key" not in rejected.text
        assert profile.custom_providers[0].api_key_encrypted not in rejected.text
    saved = await voice_client.put(f"{profile_url}/tts", json={"provider": "custom:lab", "voice": "alice"})
    assert saved.status_code == 200
    assert saved.json()["provider"] == "custom:lab"
    assert saved.json()["secrets_meta"] is None
    for response in (listed, saved):
        assert "private-key" not in response.text and "example.test" not in response.text
        assert profile.custom_providers[0].api_key_encrypted not in response.text
