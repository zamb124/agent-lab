"""HTTP TTS endpoint — batch с Transfer-Encoding: chunked.

``POST /voice/api/v1/synthesize`` — синтезировать ``text`` в аудио-поток
через платформенного TTS-провайдера (``core.ai.runtime``).
Для ``audio/wav`` внутри собирается один RIFF: потоковый TTS режет текст на
фразы и каждая даёт **отдельный** WAV; сыря конкатенация байт ломает
``<audio>`` в браузере (слышна только первая фраза). Для иных MIME чанки
пробрасываются как раньше. ``Content-Type`` — ``BaseTTSStreamer.content_type``.

После успеха — запись ``record_tts_usage`` (если request-scope содержит
``user``); пустого текста и отсутствия ``company_id`` в контексте
запроса не допускается (``Zero-Guess``). Если TTS не вернул ни одного
ненулевого чанка — ``502`` и лог ``voice.synthesize.empty_audio_body``.
HTTP ``4xx`` от Linnex Voice (``TTSInferenceHttpError``) пробрасываются
клиенту с тем же кодом и ``detail``; ответы ``5xx`` апстрима — ``502``.
Сетевые сбои до HTTP-ответа апстрима (``httpx2.RequestError``, в т.ч. нет TCP) —
``503`` с пояснением, не ``500``.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import aclosing

import httpx2
from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from apps.voice.di import Di
from core.ai.runtime import create_voice_tts_streamer
from core.billing.service import COST_ORIGIN_PLATFORM
from core.billing.speech_usage import record_tts_usage_span, require_speech_billing_subjects
from core.clients.speech_override import (
    SpeechOverride,
    SpeechProviderName,
    SpeechResponseFormat,
)
from core.clients.tts_client import TTSInferenceHttpError
from core.clients.tts_streaming import BaseTTSStreamer
from core.files.media.wav_merge import merge_wav_s16le_mono_files
from core.logging import get_logger
from core.request_scope import require_company_viewer
from core.websocket import WsCommandError

logger = get_logger(__name__)

synthesize_router = APIRouter(prefix="/api/v1", tags=["voice-synthesize"])


_INFERENCE_CLIENT_TRANSPORT_CODE: dict[int, str] = {
    400: "ws_invalid_payload",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    409: "conflict",
    410: "gone",
    422: "unprocessable",
    429: "rate_limited",
}


def _inference_tts_error_transport(exc: TTSInferenceHttpError) -> tuple[str, str]:
    if 400 <= exc.status_code < 500:
        transport = _INFERENCE_CLIENT_TRANSPORT_CODE.get(exc.status_code, "ws_invalid_payload")
    else:
        transport = "upstream"
    error_code = "ws_invalid_payload" if transport == "unprocessable" else transport
    return transport, error_code


class SynthesizeRequest(BaseModel):
    """Тело запроса к ``POST /voice/api/v1/synthesize``."""

    text: str = Field(min_length=1, description="Текст для озвучивания.")
    voice: str | None = Field(default=None, description="Override голоса.")
    language: str | None = Field(default=None, description="Override языка.")
    response_format: SpeechResponseFormat | None = Field(
        default=None,
        description="Формат аудио (wav/mp3/ogg/pcm/lpcm).",
    )
    provider: SpeechProviderName | None = Field(default=None, description="Override провайдера.")
    model: str | None = Field(default=None, description="Override модели.")


@synthesize_router.post(
    "/synthesize",
    summary="Синтезировать речь (streaming)",
    description=(
        "Принимает текст, возвращает аудио-поток. Для WAV — один корректный контейнер "
        "после полного синтеза (склейка PCM из фразовых WAV). Провайдер — core.ai.runtime "
        "(override -> per-company -> deployment-default)."
    ),
    responses={
        200: {
            "content": {
                "audio/wav": {},
                "audio/mpeg": {},
                "audio/ogg": {},
                "audio/L16": {},
            }
        },
    },
)
async def synthesize(body: SynthesizeRequest, di: Di) -> StreamingResponse:
    company_id = (await require_company_viewer(di.authz_service)).company_id
    override = SpeechOverride(
        provider=body.provider,
        model=body.model,
        voice=body.voice,
        language=body.language,
        response_format=body.response_format,
    )

    tts_streamer = await create_voice_tts_streamer(
        company_id=company_id, override=override
    )

    logger.info(
        "voice.synthesize.started",
        company_id=company_id,
        provider=tts_streamer.provider,
        text_length=len(body.text),
        response_format=body.response_format,
    )

    audio_iter = _synthesize_audio_chunks(
        tts_streamer=tts_streamer, text=body.text
    )

    body_iter = _record_usage_after_stream(
        audio_iter=audio_iter,
        tts_streamer=tts_streamer,
        company_id=company_id,
        text=body.text,
    )

    try:
        first_chunk = await anext(body_iter)
    except TTSInferenceHttpError as exc:
        transport, error_code = _inference_tts_error_transport(exc)
        logger.warning(
            "voice.synthesize.inference_http_error",
            company_id=company_id,
            provider=tts_streamer.provider,
            upstream_status=exc.status_code,
            response_status=transport,
        )
        detail = exc.detail
        if detail == "":
            detail = f"TTS provider returned HTTP {exc.status_code}"
        raise WsCommandError(transport, detail, error_code=error_code) from exc
    except httpx2.RequestError as exc:
        logger.warning(
            "voice.synthesize.tts_upstream_unreachable",
            company_id=company_id,
            provider=tts_streamer.provider,
            error_type=type(exc).__name__,
            message=str(exc),
        )
        raise WsCommandError(
            "unavailable",
            "TTS provider is unavailable: no connection to the synthesis service. Check Router availability and the selected speech model.",
            error_code="unavailable",
        ) from exc
    except StopAsyncIteration:
        logger.warning(
            "voice.synthesize.empty_audio_body",
            company_id=company_id,
            provider=tts_streamer.provider,
            char_count=len(body.text),
            total_audio_bytes=0,
            response_format=body.response_format,
        )
        raise WsCommandError(
            "upstream",
            "TTS returned 0 audio bytes; see X-Voice-Provider header and voice.synthesize.empty_audio_body log by request_id.",
            error_code="upstream",
        )

    async def stream_from_first_chunk() -> AsyncIterator[bytes]:
        async with aclosing(body_iter):
            yield first_chunk
            async for chunk in body_iter:
                yield chunk

    return StreamingResponse(
        stream_from_first_chunk(),
        media_type=tts_streamer.content_type,
        headers={"X-Voice-Provider": tts_streamer.provider},
    )


async def _single_text_stream(text: str) -> AsyncIterator[str]:
    """Одноразовый async iterator с одним text-чанком."""
    yield text


async def _synthesize_audio_chunks(
    *,
    tts_streamer: BaseTTSStreamer,
    text: str,
) -> AsyncGenerator[bytes]:
    """PCM можно передавать сразу. Для единого заголовка WAV нужна длина всей записи."""
    mime = tts_streamer.content_type.partition(";")[0].strip().lower()
    if not mime:
        raise RuntimeError("voice.synthesize requires non-empty TTS content_type.")
    wav: list[bytes] = []
    merge = mime in ("audio/wav", "audio/wave", "audio/x-wav")
    first = True
    async for audio in tts_streamer.astream(_single_text_stream(text)):
        if not audio:
            continue
        if first:
            merge = merge or (audio.startswith(b"RIFF") and audio[8:12] == b"WAVE")
            first = False
        if merge:
            wav.append(audio)
        else:
            yield audio
    if wav:
        yield merge_wav_s16le_mono_files(wav)


async def _record_usage_after_stream(
    *,
    audio_iter: AsyncGenerator[bytes],
    tts_streamer: BaseTTSStreamer,
    company_id: str,
    text: str,
) -> AsyncGenerator[bytes]:
    """Спан полной выдачи записываем после последнего фрагмента. Расчёт выполняет Router."""
    total_bytes = 0
    try:
        async with aclosing(audio_iter):
            async for chunk in audio_iter:
                total_bytes += len(chunk)
                yield chunk
    finally:
        try:
            await tts_streamer.close()
        except Exception:
            logger.warning(
                "voice.synthesize.tts_streamer_close_failed",
                company_id=company_id,
            )

    if total_bytes:
        user, company = require_speech_billing_subjects()
        await record_tts_usage_span(
            user=user,
            company=company,
            provider=tts_streamer.provider,
            char_count=len(text),
            cost_origin=COST_ORIGIN_PLATFORM,
            extra_attributes={
                "endpoint": "voice.synthesize",
                "total_audio_bytes": total_bytes,
            },
        )
        logger.info(
            "voice.synthesize.completed",
            company_id=company_id,
            provider=tts_streamer.provider,
            char_count=len(text),
            total_audio_bytes=total_bytes,
        )


__all__ = ["synthesize_router", "SynthesizeRequest"]
