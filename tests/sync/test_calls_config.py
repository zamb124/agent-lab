"""LiveKit и запись звонка читают CallsConfig и S3Config, а не get_settings."""

from __future__ import annotations

import pytest

from apps.flows.di import FlowsDi
from apps.sync.di import SyncDi
from apps.sync.models.call import SyncCall
from apps.sync.models.meetings import SyncCallRecording
from apps.sync.services.livekit_client import livekit_client, livekit_public_url
from apps.sync.services.recording_service import stop_and_finalize_recording
from core.config.models import CallsConfig
from core.di.kit import check_di


def test_sync_di_accepts_call_recording_recipe() -> None:
    plan = check_di(SyncDi)
    assert any(step.label == "@recipe call_recording_service" for step in plan.steps)


def test_sync_process_shares_one_calls_and_s3(sync_di: SyncDi) -> None:
    recordings = sync_di.call_recording_service
    speech = sync_di.speech_to_chat_poll
    assert recordings.calls is speech.calls
    assert recordings.s3 is speech.s3
    assert recordings.testing is speech.testing
    assert recordings.recording_max_duration_seconds > 0


def test_livekit_public_url_blank_configuration_raises() -> None:
    with pytest.raises(
        ValueError,
        match="calls.livekit_public_url or calls.livekit_url must be configured",
    ):
        _ = livekit_public_url(CallsConfig(livekit_url="", livekit_public_url=""))
    with pytest.raises(
        ValueError,
        match="calls.livekit_public_url or calls.livekit_url must be configured",
    ):
        _ = livekit_public_url(CallsConfig(livekit_url="   ", livekit_public_url=""))


def test_livekit_public_url_public_wins_and_blank_public_uses_internal() -> None:
    assert (
        livekit_public_url(
            CallsConfig(livekit_url="ws://internal:7880", livekit_public_url="wss://public.example")
        )
        == "wss://public.example"
    )
    assert (
        livekit_public_url(CallsConfig(livekit_url="ws://internal:7880", livekit_public_url=""))
        == "ws://internal:7880"
    )
    assert (
        livekit_public_url(
            CallsConfig(livekit_url="ws://internal:7880", livekit_public_url="  wss://trimmed  ")
        )
        == "wss://trimmed"
    )


def test_livekit_client_rejects_blank_credentials(di: FlowsDi) -> None:
    billing = di.billing_service
    with pytest.raises(ValueError, match="calls.livekit_url must be configured"):
        _ = livekit_client(
            CallsConfig(livekit_url="  ", livekit_api_key="key", livekit_api_secret="secret"),
            billing,
        )
    with pytest.raises(ValueError, match="livekit_api_key is not set in configuration"):
        _ = livekit_client(
            CallsConfig(
                livekit_url="ws://livekit", livekit_api_key="  ", livekit_api_secret="secret"
            ),
            billing,
        )
    with pytest.raises(ValueError, match="livekit_api_secret is not set in configuration"):
        _ = livekit_client(
            CallsConfig(livekit_url="ws://livekit", livekit_api_key="key", livekit_api_secret=""),
            billing,
        )


@pytest.mark.asyncio
async def test_stop_recording_rejects_missing_job_and_non_positive_duration(di: FlowsDi) -> None:
    billing = di.billing_service
    call = SyncCall(
        call_id="call_duration",
        company_id="company_duration",
        channel_id="channel_duration",
        mode="sfu",
        call_type="video",
        created_by_user_id="user_duration",
    )
    missing_job = SyncCallRecording(
        recording_id="rec_missing",
        call_id=call.call_id,
        company_id=call.company_id,
        channel_id=call.channel_id,
        namespace="ns",
        provider_job_id="",
    )
    with pytest.raises(
        ValueError,
        match="Recording rec_missing has no provider_job_id; cannot stop egress.",
    ):
        _ = await stop_and_finalize_recording(
            call=call,
            recording=missing_job,
            company_id=call.company_id,
            actor_user_id="user_duration",
            billing_service=billing,
            calls=CallsConfig(),
            recording_max_duration_seconds=0,
        )
    recording = SyncCallRecording(
        recording_id="rec_duration",
        call_id=call.call_id,
        company_id=call.company_id,
        channel_id=call.channel_id,
        namespace="ns",
        provider_job_id="egress_1",
    )
    with pytest.raises(ValueError, match="recording_max_duration_seconds must be greater than 0."):
        _ = await stop_and_finalize_recording(
            call=call,
            recording=recording,
            company_id=call.company_id,
            actor_user_id="user_duration",
            billing_service=billing,
            calls=CallsConfig(),
            recording_max_duration_seconds=0,
        )
    with pytest.raises(ValueError, match="recording_max_duration_seconds must be greater than 0."):
        _ = await stop_and_finalize_recording(
            call=call,
            recording=recording,
            company_id=call.company_id,
            actor_user_id="user_duration",
            billing_service=billing,
            calls=CallsConfig(),
            recording_max_duration_seconds=-1,
        )
