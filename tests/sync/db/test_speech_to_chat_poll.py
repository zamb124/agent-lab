"""Опрос речи в ленту: lock Redis процесса и отказы до LiveKit."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from apps.sync.di import SyncDi
from apps.sync.models.call import SyncCall
from apps.sync.models.channel import SyncChannel
from apps.sync.models.channels import ChannelType
from apps.sync.models.speech_egress import SyncCallSpeechEgressTrack
from apps.sync.realtime.speech_to_chat_workflow import SpeechToChatPoll, SpeechToChatPollOutcome
from core.config import get_settings
from core.config.models import CallsConfig, S3Config, SpeechToChatConfig


def _lock_key(company_id: str, call_id: str) -> str:
    return f"sync:stc_poll:{company_id}:{call_id}"


def _channel(
    *,
    unique_id: str,
    company_id: str,
    speech_to_chat_enabled: bool,
    channel_company_id: str | None = None,
) -> SyncChannel:
    return SyncChannel(
        channel_id=f"ch_{unique_id}",
        company_id=company_id if channel_company_id is None else channel_company_id,
        namespace=f"ns_{unique_id}_stc",
        channel_type=ChannelType.TOPIC.value,
        name="speech",
        is_private=False,
        created_at=datetime.now(tz=UTC),
        created_by_user_id=f"u_{unique_id}",
        speech_to_chat_enabled=speech_to_chat_enabled,
    )


def _call(
    *,
    unique_id: str,
    company_id: str,
    channel_id: str,
    status: str,
    livekit_room_name: str | None,
) -> SyncCall:
    return SyncCall(
        call_id=f"call_{unique_id}",
        company_id=company_id,
        channel_id=channel_id,
        mode="sfu",
        call_type="video",
        status=status,
        livekit_room_name=livekit_room_name,
        created_at=datetime.now(tz=UTC),
        created_by_user_id=f"u_{unique_id}",
    )


def _poll_s3_disabled(di: SyncDi, calls: CallsConfig | None = None) -> SpeechToChatPoll:
    """S3 выключен у экземпляра, даже если в conf он включён. LiveKit — закрытый порт."""
    base = di.speech_to_chat_poll
    injected = base.calls if calls is None else calls
    dead_livekit = injected.model_copy(
        update={
            "livekit_url": "http://127.0.0.1:9",
            "livekit_api_key": "k",
            "livekit_api_secret": "s",
        }
    )
    return SpeechToChatPoll(
        di.redis_client,
        dead_livekit,
        S3Config(enabled=False, bucket_name=""),
        base.testing,
        di.files_service,
        di.message_service,
        di.billing_service,
    )


@pytest.mark.asyncio
async def test_poll_sleep_and_lock_retry_read_injected_calls(sync_di: SyncDi) -> None:
    base = sync_di.speech_to_chat_poll
    stc = base.calls.speech_to_chat.model_copy(
        update={
            "poll_initial_delay_seconds": 17.5,
            "poll_interval_seconds": 19.5,
            "poll_lock_busy_retry_seconds": 3.5,
        }
    )
    calls = base.calls.model_copy(update={"speech_to_chat": stc})
    poll = _poll_s3_disabled(sync_di, calls)
    assert poll.poll_sleep_seconds(is_continuation=False) == 17.5
    assert poll.poll_sleep_seconds(is_continuation=True) == 19.5
    assert poll.lock_busy_retry_seconds() == 3.5
    live = get_settings().calls.speech_to_chat
    assert live.poll_initial_delay_seconds != 17.5
    assert live.poll_interval_seconds != 19.5
    assert live.poll_lock_busy_retry_seconds != 3.5


def test_speech_to_chat_config_rejects_refresh_not_shorter_than_lock_ttl() -> None:
    with pytest.raises(ValidationError, match="poll_lock_refresh_interval_seconds"):
        _ = SpeechToChatConfig(
            poll_lock_ttl_seconds=60,
            poll_lock_refresh_interval_seconds=60,
        )
    with pytest.raises(ValidationError, match="poll_lock_refresh_interval_seconds"):
        _ = SpeechToChatConfig(
            poll_lock_ttl_seconds=60,
            poll_lock_refresh_interval_seconds=61,
        )


@pytest.mark.asyncio
async def test_run_cycle_missing_call_does_not_take_lock(
    sync_di: SyncDi,
    sync_db_clean: None,
    company_id: str,
    unique_id: str,
) -> None:
    _ = sync_db_clean
    call_id = f"missing_{unique_id}"
    outcome = await _poll_s3_disabled(sync_di).run_cycle(call_id=call_id, company_id=company_id)
    assert outcome == SpeechToChatPollOutcome(schedule_next=False)
    assert await sync_di.redis_client.get(_lock_key(company_id, call_id)) is None


@pytest.mark.asyncio
async def test_run_cycle_inactive_call_does_not_take_lock(
    sync_di: SyncDi,
    sync_db_clean: None,
    company_id: str,
    unique_id: str,
) -> None:
    _ = sync_db_clean
    channel = _channel(unique_id=unique_id, company_id=company_id, speech_to_chat_enabled=True)
    _ = await SyncChannel.objects.create(instance=channel)
    call = _call(
        unique_id=unique_id,
        company_id=company_id,
        channel_id=channel.channel_id,
        status="ended",
        livekit_room_name=f"room-{unique_id}",
    )
    _ = await SyncCall.objects.create(instance=call)
    outcome = await _poll_s3_disabled(sync_di).run_cycle(
        call_id=call.call_id, company_id=company_id
    )
    assert outcome == SpeechToChatPollOutcome(schedule_next=False)
    assert await sync_di.redis_client.get(_lock_key(company_id, call.call_id)) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("room_name", [None, ""])
async def test_run_cycle_without_room_does_not_take_lock(
    sync_di: SyncDi,
    sync_db_clean: None,
    company_id: str,
    unique_id: str,
    room_name: str | None,
) -> None:
    _ = sync_db_clean
    channel = _channel(unique_id=unique_id, company_id=company_id, speech_to_chat_enabled=True)
    _ = await SyncChannel.objects.create(instance=channel)
    call = _call(
        unique_id=unique_id,
        company_id=company_id,
        channel_id=channel.channel_id,
        status="active",
        livekit_room_name=room_name,
    )
    _ = await SyncCall.objects.create(instance=call)
    outcome = await _poll_s3_disabled(sync_di).run_cycle(
        call_id=call.call_id, company_id=company_id
    )
    assert outcome == SpeechToChatPollOutcome(schedule_next=False)
    assert await sync_di.redis_client.get(_lock_key(company_id, call.call_id)) is None


@pytest.mark.asyncio
async def test_run_cycle_missing_channel_raises(
    sync_di: SyncDi,
    sync_db_clean: None,
    company_id: str,
    unique_id: str,
) -> None:
    _ = sync_db_clean
    call = _call(
        unique_id=unique_id,
        company_id=company_id,
        channel_id=f"absent_{unique_id}",
        status="active",
        livekit_room_name=f"room-{unique_id}",
    )
    _ = await SyncCall.objects.create(instance=call)
    with pytest.raises(ValueError, match="not found"):
        _ = await _poll_s3_disabled(sync_di).run_cycle(call_id=call.call_id, company_id=company_id)
    assert await sync_di.redis_client.get(_lock_key(company_id, call.call_id)) is None


@pytest.mark.asyncio
async def test_run_cycle_cross_tenant_channel_no_company_guard(
    sync_di: SyncDi,
    sync_db_clean: None,
    company_id: str,
    unique_id: str,
) -> None:
    """Tenant derive из строки канала: company-гварда воркера больше нет (sync.mdc).

    Цикл доходит до S3-disabled early-exit и завершается штатно."""
    _ = sync_db_clean
    channel = _channel(
        unique_id=unique_id,
        company_id=company_id,
        speech_to_chat_enabled=True,
        channel_company_id=f"other_{unique_id}",
    )
    _ = await SyncChannel.objects.create(instance=channel)
    call = _call(
        unique_id=unique_id,
        company_id=company_id,
        channel_id=channel.channel_id,
        status="active",
        livekit_room_name=f"room-{unique_id}",
    )
    _ = await SyncCall.objects.create(instance=call)
    outcome = await _poll_s3_disabled(sync_di).run_cycle(
        call_id=call.call_id, company_id=company_id
    )
    assert outcome == SpeechToChatPollOutcome(schedule_next=False, next_delay="normal")


@pytest.mark.asyncio
async def test_run_cycle_speech_disabled_does_not_take_lock(
    sync_di: SyncDi,
    sync_db_clean: None,
    company_id: str,
    unique_id: str,
) -> None:
    _ = sync_db_clean
    channel = _channel(unique_id=unique_id, company_id=company_id, speech_to_chat_enabled=False)
    _ = await SyncChannel.objects.create(instance=channel)
    call = _call(
        unique_id=unique_id,
        company_id=company_id,
        channel_id=channel.channel_id,
        status="active",
        livekit_room_name=f"room-{unique_id}",
    )
    _ = await SyncCall.objects.create(instance=call)
    outcome = await _poll_s3_disabled(sync_di).run_cycle(
        call_id=call.call_id, company_id=company_id
    )
    assert outcome == SpeechToChatPollOutcome(schedule_next=False, next_delay="normal")
    assert await sync_di.redis_client.get(_lock_key(company_id, call.call_id)) is None


@pytest.mark.asyncio
async def test_run_cycle_s3_disabled_releases_lock_for_the_next_tick(
    sync_di: SyncDi,
    sync_db_clean: None,
    company_id: str,
    unique_id: str,
) -> None:
    _ = sync_db_clean
    channel = _channel(unique_id=unique_id, company_id=company_id, speech_to_chat_enabled=True)
    _ = await SyncChannel.objects.create(instance=channel)
    call = _call(
        unique_id=unique_id,
        company_id=company_id,
        channel_id=channel.channel_id,
        status="active",
        livekit_room_name=f"room-{unique_id}",
    )
    _ = await SyncCall.objects.create(instance=call)
    poll = _poll_s3_disabled(sync_di)
    key = _lock_key(company_id, call.call_id)
    first = await poll.run_cycle(call_id=call.call_id, company_id=company_id)
    assert first == SpeechToChatPollOutcome(schedule_next=False, next_delay="normal")
    assert await sync_di.redis_client.get(key) is None
    second = await poll.run_cycle(call_id=call.call_id, company_id=company_id)
    assert second == SpeechToChatPollOutcome(schedule_next=False, next_delay="normal")
    assert await sync_di.redis_client.get(key) is None


@pytest.mark.asyncio
async def test_run_cycle_busy_lock_keeps_holder_token(
    sync_di: SyncDi,
    sync_db_clean: None,
    company_id: str,
    unique_id: str,
) -> None:
    _ = sync_db_clean
    channel = _channel(unique_id=unique_id, company_id=company_id, speech_to_chat_enabled=True)
    _ = await SyncChannel.objects.create(instance=channel)
    call = _call(
        unique_id=unique_id,
        company_id=company_id,
        channel_id=channel.channel_id,
        status="active",
        livekit_room_name=f"room-{unique_id}",
    )
    _ = await SyncCall.objects.create(instance=call)
    key = _lock_key(company_id, call.call_id)
    held = await sync_di.redis_client.set_nx(key, "holder-token", 60)
    assert held is True
    outcome = await _poll_s3_disabled(sync_di).run_cycle(
        call_id=call.call_id, company_id=company_id
    )
    assert outcome == SpeechToChatPollOutcome(schedule_next=True, next_delay="lock_busy")
    assert await sync_di.redis_client.get(key) == "holder-token"


@pytest.mark.asyncio
async def test_stop_egresses_without_rows_returns_before_actor_check(
    sync_di: SyncDi,
    sync_db_clean: None,
    company_id: str,
    unique_id: str,
) -> None:
    _ = sync_db_clean
    await _poll_s3_disabled(sync_di).stop_egresses(
        call_id=f"call_{unique_id}",
        company_id=company_id,
        room_name=f"room-{unique_id}",
        actor_user_id="   ",
    )


@pytest.mark.asyncio
async def test_stop_egresses_blank_actor_raises_and_keeps_row(
    sync_di: SyncDi,
    sync_db_clean: None,
    company_id: str,
    unique_id: str,
) -> None:
    _ = sync_db_clean
    row = SyncCallSpeechEgressTrack(
        row_id=f"row_{unique_id}",
        call_id=f"call_{unique_id}",
        company_id=company_id,
        channel_id=f"ch_{unique_id}",
        participant_identity=f"u_{unique_id}",
        track_sid=f"TR_{unique_id}",
        egress_id=f"EG_{unique_id}",
        segments_posted=0,
    )
    assert await SyncCallSpeechEgressTrack.set(row)
    with pytest.raises(ValueError, match="actor_user_id is required"):
        await _poll_s3_disabled(sync_di).stop_egresses(
            call_id=row.call_id,
            company_id=company_id,
            room_name=f"room-{unique_id}",
            actor_user_id="",
        )
    kept = await SyncCallSpeechEgressTrack.by_call_and_track(row.call_id, row.track_sid)
    assert kept is not None
    assert kept.egress_id == row.egress_id
    assert kept.segments_posted == 0
