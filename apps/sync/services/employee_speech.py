"""Изолированное обращение с одной дорожки → inbox → ответ A2A → речь."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

from a2a.types import TaskArtifactUpdateEvent, TaskState

from core.a2a.codec import (
    get_part_data,
    mapping_from_struct,
    part_has_data,
    task_to_json_dict,
)
from core.a2a.task_json import task_response_text
from core.a2a.task_projection import TaskProjectionAccumulator
from core.a2a.task_stream import parse_event, task_stream_channel
from core.ai.runtime import synthesize_speech_audio, transcribe_audio_bytes
from core.billing.service import COST_ORIGIN_PLATFORM
from core.billing.speech_usage import record_stt_usage_span, record_tts_usage_span
from core.capabilities.cancellation import TaskCancellation
from core.clients.redis_client import RedisClient
from core.clients.speech_override import SpeechOverride
from core.events.publisher import publish_domain_event
from core.files.media.pcm_to_wav import pcm_s16le_mono_to_wav
from core.i18n import t
from core.identity.employee_turn import EMPLOYEE_ADDRESSED, TURN_TTL, EmployeeSpeech, EmployeeTurn
from core.models.i18n_models import Language
from core.models.identity_models import Company, User
from core.models.voice_models import CompanyVoiceProvider
from core.ui_document.protocol import RESPONSE_ARTIFACT_NAME
from core.worktracker.receipts import CREATE_WORK_ITEM, WorkItemReceipts

INPUT_RATE = 16000


@dataclass(frozen=True, slots=True)
class EmployeeAnswer:
    text: str
    voice: SpeechOverride
    created_count: int


def _observe_action(
    event: TaskArtifactUpdateEvent, turn: EmployeeTurn, actions: WorkItemReceipts
) -> None:
    """Only standalone, paired tool artifacts of this task can affect the count."""
    artifact = event.artifact
    if (
        not artifact.name.startswith(("tool_call:", "tool_result:"))
        or event.task_id != turn.task_id
        or event.context_id != turn.context_id
        or event.append
        or not event.last_chunk
        or len(artifact.parts) != 1
        or not part_has_data(artifact.parts[0])
    ):
        return
    data = get_part_data(artifact.parts[0])
    if not isinstance(data, dict) or data.get("tool") != CREATE_WORK_ITEM:
        return
    call_id = data.get("tool_call_id")
    if not isinstance(call_id, str) or not call_id:
        return
    if artifact.name == f"tool_call:{call_id}":
        actions.called(event.task_id, call_id, CREATE_WORK_ITEM)
    elif artifact.name == f"tool_result:{call_id}":
        content = data.get("result")
        actions.completed(event.task_id, call_id, content if isinstance(content, str) else "")


async def _reply(
    redis: RedisClient, turn: EmployeeTurn, company_id: str
) -> tuple[str, WorkItemReceipts]:
    """Only the completed response is spoken. Tool data never enters the speech projection."""
    actions = WorkItemReceipts()
    projection = TaskProjectionAccumulator(task_id=turn.task_id, context_id=turn.context_id)
    channel = task_stream_channel(turn.task_id)
    sub = await redis.open_pubsub()
    try:
        await sub.subscribe(channel)
        ack = await sub.get_message(ignore_subscribe_messages=False, timeout=3)
        if ack is None or ack["type"] != "subscribe":
            raise TimeoutError("Missing reply subscription")
        await publish_domain_event(
            EMPLOYEE_ADDRESSED,
            {"turn_id": turn.turn_id},
            company_id=company_id,
            actor_user_id=turn.speaker_user_id,
            correlation_id=turn.turn_id,
        )
        while not projection.has_final_status:
            message = await sub.get_message(ignore_subscribe_messages=True, timeout=TURN_TTL)
            if message is None:
                raise TimeoutError("Missing reply")
            event = parse_event(message["data"])
            if (
                isinstance(event, TaskArtifactUpdateEvent)
                and event.artifact.name != RESPONSE_ARTIFACT_NAME
            ):
                _observe_action(event, turn, actions)
                continue
            identity = mapping_from_struct(event.metadata).get("platformEventId")
            projection.apply(event, event_identity=identity if isinstance(identity, str) else None)
        task = projection.build_task(require_final_status=True)
        if task.status.state != TaskState.TASK_STATE_COMPLETED:
            raise ValueError("No completed answer")
        answer = task_response_text(task_to_json_dict(task))
        if not answer:
            raise ValueError("No spoken answer")
        return answer[:2000], actions
    finally:
        await sub.close_subscription(channel)


async def _creation_warning(company_id: str, voice: SpeechOverride, count: int) -> str:
    # A model may say "done" even after a rejected or partial write.
    # Never repeat that claim or read a raw tool error to the room.
    locale = voice.language
    if not locale:
        settings = await CompanyVoiceProvider.by_kind(company_id=company_id, kind="tts")
        locale = settings.language if settings else None
    language = Language.EN if locale and locale.lower().startswith("en") else Language.RU
    key = "employee_partial" if count else "employee_unconfirmed"
    return await asyncio.to_thread(t, f"sync.call_overlay.{key}", language)


async def ask_employee(redis: RedisClient, turn: EmployeeTurn, company_id: str) -> EmployeeAnswer:
    """Hand off one attributed transcript. Keep the reply separate from audio delivery."""
    key = turn.key(company_id)
    # Only the publisher may cancel the task or consume/delete its voice profile.
    if not await turn.reserve(redis, company_id):
        raise ValueError("Duplicate or expired employee turn")
    try:
        async with asyncio.timeout(TURN_TTL):
            text, actions = await _reply(redis, turn, company_id)
            profile = await redis.getdel(f"{key}:voice")
            if profile is None:
                raise ValueError("Missing employee voice profile")
            voice = SpeechOverride.model_validate_json(profile)
            if actions.unconfirmed:
                text = await _creation_warning(company_id, voice, actions.count)
            return EmployeeAnswer(text, voice, actions.count)
    except asyncio.CancelledError, TimeoutError:
        await TaskCancellation(company_id, turn.task_id, redis).cancel()
        raise
    finally:
        _ = await redis.delete(key, f"{key}:voice")


async def transcribe_speech(
    company: Company, speaker: User, participant_sid: str, track_sid: str, pcm: bytes
) -> EmployeeSpeech:
    company_id = company.company_id
    result = await transcribe_audio_bytes(
        company_id=company_id,
        audio_bytes=pcm_s16le_mono_to_wav(pcm, sample_rate=INPUT_RATE),
        file_name="question.wav",
        content_type="audio/wav",
    )
    await record_stt_usage_span(
        company=company,
        user=speaker,
        provider=result.provider,
        audio_seconds=len(pcm) / (2 * INPUT_RATE),
        cost_origin=COST_ORIGIN_PLATFORM,
        extra_attributes={"endpoint": "sync.call.employee"},
    )
    return EmployeeSpeech(
        speaker_user_id=speaker.user_id,
        participant_sid=participant_sid,
        track_sid=track_sid,
        text=result.text.strip(),
    )


async def synthesize_answer(
    company: Company, speaker: User, text: str, voice: SpeechOverride
) -> bytes:
    async with asyncio.timeout(TURN_TTL):
        audio = await synthesize_speech_audio(
            company_id=company.company_id,
            text=text,
            override=voice,
            response_format="wav",
        )
        await record_tts_usage_span(
            user=speaker,
            company=company,
            provider=audio.provider,
            char_count=len(text),
            cost_origin=COST_ORIGIN_PLATFORM,
            extra_attributes={"endpoint": "sync.call.employee"},
        )
        return audio.audio_bytes
