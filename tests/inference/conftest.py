"""One resident model per artifact in the stack. Workers only own request context."""

import pytest

from core.authz.company_sync import sync_company_member_roles
from core.models.billing_resource_price import BillingResourcePrice
from core.models.identity_models import Company, User
from tests.fixtures.router_billing import admission
from tests.inference.builders import SpeechModels


@pytest.fixture
async def audio_actor(system_user_id, authz_service):
    """Reuse the stack's warmed models with a fresh tenant and budget per test."""
    cid = (await admission(system_user_id)).company_id
    company = await Company.get(cid)
    user = await User.get(system_user_id)
    assert company and user
    await sync_company_member_roles(authz_service, company_id=cid, user_id=system_user_id, roles=["owner"])
    await BillingResourcePrice.replace_catalog(cid, {
        "stt": {"inference": 0.0}, "tts": {"inference": 0.0}, "vad": {"inference": 0.0},
    })
    return company, user


@pytest.fixture
def speech_models(live_speech_ready, audio_actor) -> SpeechModels:
    company, user = audio_actor
    stt, tts = live_speech_ready
    assert stt.hf_model_id == "ai-sage/GigaAM-v3"
    assert tts.hf_model_id == "Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice"
    return SpeechModels(company, user, stt, tts)
