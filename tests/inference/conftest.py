"""One resident model per artifact in the stack. Workers only own request context."""

import pytest

from core.authz.company_sync import sync_company_member_roles
from core.config.models import InferenceSTTModelEntry, InferenceTTSModelEntry
from core.models.billing_resource_price import BillingResourcePrice
from core.models.identity_models import Company, User
from tests.fixtures.router_billing import admission
from tests.inference.builders import STTClient, TTSClient


@pytest.fixture
async def audio_actor(system_user_id, authz_service) -> tuple[Company, User]:
    """Use a fresh tenant and budget per test."""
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
def stt_client(live_stt_ready: InferenceSTTModelEntry, audio_actor: tuple[Company, User]) -> STTClient:
    return STTClient(*audio_actor, live_stt_ready)


@pytest.fixture
def tts_client(live_tts_ready: InferenceTTSModelEntry, audio_actor: tuple[Company, User]) -> TTSClient:
    return TTSClient(*audio_actor, live_tts_ready)
