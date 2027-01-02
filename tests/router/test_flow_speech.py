"""Saved Flow → Voice WS → compiled Router → real control, billing and execution boundaries."""

import asyncio
import json
import threading
from collections.abc import AsyncIterator
from dataclasses import fields
from decimal import Decimal
from pathlib import Path
from typing import Literal
from unittest.mock import Mock, patch
from urllib.parse import urlencode
from uuid import uuid4

import httpx2
import pytest
import websockets
from fastapi import FastAPI, Request, Response
from pydantic import SecretStr

from apps.flows.config import get_settings as get_flow_settings
from apps.flows.di import FlowsDi
from apps.flows.realtime.operations import op_flows_update, op_flows_voice_session_query
from apps.flows.src.files.audio_input import transcribe_incoming_audio_files
from apps.flows.src.models.flow_api import FlowCreateRequest, FlowVoiceSessionQueryRequest
from apps.flows.src.models.flow_config import FlowConfig
from apps.flows.src.runners.capability_context import capability_execution_context
from apps.flows.src.services.flow_speech_resolve import attach_flow_speech_layers_to_context
from apps.frontend.di import FrontendDi
from apps.inference.scheduler import ExecutionStopped, check_cancelled
from apps.voice.api.company_voice_providers import (
    CompanyVoiceProviderUpsertRequest,
    delete_company_voice_provider,
    list_company_voice_providers,
    upsert_company_voice_provider,
)
from apps.voice.api.session import router as voice_router
from apps.voice.config import get_voice_settings
from apps.voice.di import VoiceDi
from apps.voice.services.session_providers import VoiceSessionProviders
from core.ai.inference import invoke
from core.ai.router_access import RouterApplicationAccess
from core.ai.router_control import RouterControl
from core.ai.router_routes import RouterDeployment
from core.ai.runtime import synthesize_speech_audio, transcribe_audio_bytes
from core.api.router_control import RouterControlHttp
from core.app.health_payload import build_health_payload
from core.authz import AuthzService
from core.authz.company_sync import sync_company_member_roles
from core.capabilities import CapabilityCallRequest
from core.capabilities.document_operations import DocumentOperations
from core.clients.documents_client import DocumentsClient
from core.clients.speech_override import SpeechOverride
from core.clients.voice_resolver import require_voice_resolver
from core.config import ProxyConfig, get_settings
from core.config.models import InferenceInfraConfig, InferenceTextModelEntry
from core.context import get_context, reset_context, set_context
from core.di.platform import PlatformDi
from core.files.create_spec import FileSourceKind, FileSourceRef
from core.files.file_ref import FileRef
from core.files.media.transcriber import MediaTranscriber
from core.files.object_store.principals import SystemPrincipal
from core.files.registry import build_file_create_spec
from core.identity.membership_revocation import MembershipRevocationRegistry
from core.models.billing_models import UsageRecord
from core.models.billing_resource_price import BillingResourcePrice
from core.models.context_models import Context
from core.models.flow_speech_settings import FlowSpeechSettings
from core.models.identity_models import Company, User
from core.models.inference_model import (
    InferenceModel,
    inference_entry_params,
)
from core.models.router_operation import RouterOperation
from core.models.voice_providers_catalog import VoiceProvidersCatalogPayload
from core.text_transforms.service import TextTransformService
from core.types import require_json_object
from core.utils.tokens import get_token_service
from core.voice.operations import op_voice_providers_catalog
from core.websocket import WsCommandError
from tests.fixtures.audio_bytes import minimal_wav_silence, mp4_with_audio
from tests.fixtures.emulators import EmulatorServer
from tests.fixtures.router_billing import admission
from tests.fixtures.services import LiveStack
from tests.fixtures.test_database_env import (
    TEST_PERMIT_PUBLIC,
    TEST_ROUTER_CONTROL_TOKEN,
    TEST_ROUTER_INFERENCE_TOKEN,
    TEST_WARMUP_PRIVATE,
)
from tests.flows.fixtures.state import workflow_state
from tests.router.client import inference_router, running_router


@pytest.mark.inference_cpu
@pytest.mark.timeout(90)
async def test_flow_voice_execution(
    inference_dsn: str | None,
    di: FlowsDi,
    frontend_di: FrontendDi,
    router_executable: Path,
    emulator_server: EmulatorServer,
    control: RouterControl,
    system_user_id: str,
    authz_service: AuthzService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from apps.inference.http import execute
    from apps.inference.runtime import Runtime
    from apps.inference.stt.engines import LocalSTTEngine
    from apps.inference.tts.engines import LocalTTSEngine

    user = await User.get(system_user_id)
    account = await admission(system_user_id)
    cid = account.company_id
    company = await Company.get(cid)
    assert company and user
    await sync_company_member_roles(
        authz_service, company_id=cid, user_id=system_user_id, roles=["owner"]
    )
    await BillingResourcePrice.replace_catalog(
        cid, {"stt": {"inference": 0.0}, "tts": {"inference": 0.0}}
    )
    # Initialize Flows before binding the shared Router endpoint.
    _ = get_flow_settings()
    settings = get_settings()
    voice_config = require_voice_resolver().voice
    for backend in (voice_config.stt.inference, voice_config.tts.inference):
        monkeypatch.setattr(backend, "enabled", True)
    tokens = get_token_service()
    session = tokens.create_token(system_user_id, cid, session_id=uuid4().hex)
    ctx = Context(user=user, active_company=company, channel="test")
    token = set_context(ctx)
    deployment = RouterDeployment(
        service_token=SecretStr(TEST_ROUTER_CONTROL_TOKEN), network="test", inference_project="inference"
    )
    access = RouterApplicationAccess(
        authz_service, control, deployment, settings.llm, ProxyConfig()
    )
    components = {field.name: getattr(di, field.name) for field in fields(PlatformDi)}
    components.update(authz_service=authz_service, billing_service=control.billing)
    voice_di = VoiceDi(**components, session_providers=VoiceSessionProviders(get_voice_settings()))
    runtime = Runtime(
        InferenceInfraConfig(accelerator="cpu"), permit_public_key=TEST_PERMIT_PUBLIC, warmup_key=SecretStr(TEST_WARMUP_PRIVATE), replica_token=SecretStr(TEST_ROUTER_INFERENCE_TOKEN)
    )
    calls = []
    rows = []
    wav = minimal_wav_silence(duration_sec=1.0)
    pcm = bytes([7, 2]) * 800
    prefix = uuid4().hex[:10]

    async def dispatch(method: str, request: Request) -> Response:
        return await execute(method, request, runtime)

    def recognize(items):
        (item,) = items
        assert item.audio_bytes.startswith(b"RIFF")
        calls.append(("stt", item.model, item.language))
        return ["heard-" + item.model]

    spoken: list[str] = []
    decoding, interrupted = threading.Event(), threading.Event()

    def speak(**kwargs):
        spoken.append(kwargs["text"])
        calls.append(
            (
                "tts",
                kwargs["api_model_id"],
                kwargs["voice_override"],
                kwargs["response_format"],
                kwargs["sample_rate_override"],
            )
        )
        if kwargs["text"].startswith("Остановите"):
            decoding.set()
            for _ in range(500):
                try:
                    check_cancelled()
                except ExecutionStopped:
                    interrupted.set()
                    raise
                _ = interrupted.wait(0.01)
            raise AssertionError("Voice interruption did not reach the device")
        return pcm if kwargs["response_format"] == "pcm" else wav

    app = emulator_server.app
    start = len(app.router.routes)
    origin = emulator_server.origin
    app.add_api_route("/v1/{method:path}", dispatch, methods=["POST"])
    app.add_api_route("/control/{action}", RouterControlHttp(access).handle, methods=["POST"])
    app.include_router(voice_router)

    async def publish(kind, suffix):
        name = f"{prefix}-{kind}-{suffix}"
        row = await InferenceModel.objects.create(
            instance=InferenceModel(
                model_id=str(uuid4()),
                kind=kind,
                api_model_id=name,
                hf_model_id=f"test/{name}",
                status="warming",
                generation=uuid4().hex,
                artifact_revision="test",
                params={"backend": "whisper"}
                if kind == "stt"
                else {"voice": "serena", "sample_rate": 24000},
            )
        )
        rows.append(row)
        if kind == "stt":
            response = await invoke(
                "audio/transcriptions",
                {"model": name, "language": "en"},
                audio=wav,
                timeout=10,
                purpose="warmup", warmup_key=SecretStr(TEST_WARMUP_PRIVATE), target_revision=row.artifact_revision,
                target_generation=row.generation,
            )
        else:
            response = await invoke(
                "audio/speech",
                {"model": name, "input": "Warm.", "response_format": "wav"},
                timeout=10,
                purpose="warmup", warmup_key=SecretStr(TEST_WARMUP_PRIVATE), target_revision=row.artifact_revision,
                target_generation=row.generation,
            )
        assert response.status_code == 200, response.text[:100]
        row.status, row.ready_until = "ready", InferenceModel.deadline()
        await row.save(update_fields={"status", "ready_until"})
        return name

    async def save(label, stt, tts):
        flow = FlowConfig.model_validate(
            {
                "flow_id": prefix + label,
                "name": label,
                "entry": "main",
                "nodes": {"main": {"node_type": "llm_node", "prompt": "main", "tools": []}},
                "edges": [{"from_node": "main", "to_node": None}],
                "speech": {
                    "stt": {"provider": "inference", "model": stt, "language": "en"},
                    "tts": {
                        "provider": "inference",
                        "model": tts,
                        "voice": "serena",
                        "language": "ru",
                        "sample_rate": 16000,
                        "response_format": "pcm",
                    },
                    "vad": {"provider": "mock", "threshold": 0, "sample_rate": 8000},
                },
                "branches": {"sales": {"name": "Sales", "speech": {"tts": {"voice": "ryan"}}}},
            }
        )
        assert await FlowConfig.create_version(flow)
        await di.flow_access_service.sync_flow_saved(
            flow, company_id=cid, owner_user_id=system_user_id
        )
        return flow.flow_id

    async def revise(flow_id, **changes):
        current = await FlowConfig.current_for_flow(flow_id)
        assert current
        payload = FlowCreateRequest.model_validate(
            {
                "flow_id": flow_id,
                "base_version": current.version,
                "name": current.name,
                "entry": current.entry,
                "nodes": current.nodes,
                "edges": current.edges,
                "branches": current.model_dump()["branches"],
                **changes,
            }
        )
        with patch("apps.flows.src.services.flow_write_service.sync_flow_employee"):
            return await op_flows_update(payload, user=user, di=di)

    async def query(flow_id, branch):
        response = await op_flows_voice_session_query(
            FlowVoiceSessionQueryRequest(flow_id=flow_id, branch_id=branch),
            user=user,
            di=di,
        )
        return response.query

    try:
        with (
            patch("apps.voice.api.session.require_di", return_value=voice_di),
            patch.object(LocalSTTEngine, "transcribe_batch", side_effect=recognize),
            patch.object(LocalTTSEngine, "synthesize", side_effect=speak),
        ):
            async with runtime.serving(), inference_router(router_executable, origin, access, inference_dsn) as (
                url,
                process,
            ):
                with patch.object(settings.server, "router_service_url", url.removesuffix("/v1")):
                    a, b = await publish("stt", "a"), await publish("stt", "b")
                    x, y = await publish("tts", "x"), await publish("tts", "y")
                    first, second = await save("first", a, x), await save("second", b, y)
                    calls.clear()
                    with pytest.raises(WsCommandError):
                        await query(first, "missing")
                    for invalid in (
                        {"tts_response_format": "invalid"},
                        {"tts_sample_rate": "0"},
                        {"stt_provider_name": "unknown"},
                        {"vad_threshold": "1.1"},
                        {"vad_sample_rate": "12000"},
                    ):
                        ws_url = origin.replace("http:", "ws:") + "/api/ws/session/" + uuid4().hex
                        with pytest.raises(websockets.exceptions.InvalidStatus) as rejected:
                            async with websockets.connect(
                                ws_url + "?" + urlencode({"company_id": cid, **invalid}),
                                proxy=None,
                                additional_headers={"Cookie": "auth_token=" + session},
                            ):
                                pytest.fail("Invalid speech configuration accepted")
                        assert rejected.value.response.status_code == 403
                    assert not calls
                    for flow_id, branch, stt, tts, voice in [
                        (first, "sales", a, x, "ryan"),
                        (second, "default", b, y, "serena"),
                        (first, "default", a, x, "serena"),
                    ]:
                        params = await query(flow_id, branch)
                        assert params == {
                            "stt_provider_name": "inference",
                            "stt_model": stt,
                            "stt_language": "en",
                            "tts_provider_name": "inference",
                            "tts_model": tts,
                            "tts_language": "ru",
                            "tts_voice": voice,
                            "tts_response_format": "pcm",
                            "tts_sample_rate": "16000",
                            "vad_provider_name": "mock",
                            "vad_threshold": "0.0",
                            "vad_sample_rate": "8000",
                        }
                        ws_url = origin.replace("http:", "ws:") + "/api/ws/session/" + uuid4().hex
                        async with (
                            asyncio.timeout(12),
                            websockets.connect(
                                ws_url + "?" + urlencode({"company_id": cid, **params}),
                                proxy=None,
                                additional_headers={"Cookie": "auth_token=" + session},
                            ) as ws,
                        ):
                            media = json.loads(await ws.recv())
                            assert (
                                media["type"] == "media_config" and media["sample_rate"] == 16000
                            ), media
                            assert media["mime"] == "audio/L16"
                            for chunk in [pcm[:1024]] * 12 + [bytes(1024)] * 32:
                                await ws.send(chunk)
                            while True:
                                event = json.loads(await ws.recv())
                                assert event["type"] != "error", event
                                if event["type"] == "transcript" and event["final"]:
                                    assert (
                                        event["text"] == "heard-" + stt
                                        and event["language"] == "en"
                                    )
                                    break
                            if branch == "sales":
                                await ws.send(json.dumps({"type": "speak", "text": "Остановите речь.", "final": True}))
                                assert json.loads(await ws.recv()) == {"type": "tts_state", "state": "playing"}
                                assert await asyncio.to_thread(decoding.wait, 3)
                                await ws.send(json.dumps({"type": "stop_playback"}))
                                assert json.loads(await ws.recv()) == {"type": "tts_state", "state": "stopped"}
                                assert await asyncio.to_thread(interrupted.wait, 3)
                            await ws.send(
                                json.dumps({"type": "speak", "text": "Добрый день!", "final": True})
                            )
                            assert json.loads(await ws.recv()) == {"type": "tts_state", "state": "playing"}
                            assert await ws.recv() == pcm
                            assert json.loads(await ws.recv()) == {"type": "tts_state", "state": "stopped"}
                        turns = 2 if branch == "sales" else 1
                        assert calls == [("stt", stt, "en")] + [("tts", tts, voice, "pcm", 16000)] * turns
                        calls.clear()
                    flow = await FlowConfig.current_for_flow(first)
                    assert flow
                    attach_flow_speech_layers_to_context(ctx, flow, "sales")
                    restored = Context.model_validate_json(ctx.model_dump_json())
                    profile = FlowSpeechSettings.from_metadata(restored.metadata)
                    stt_layer, tts_layer, _ = profile.overrides()
                    result = await transcribe_audio_bytes(
                        company_id=cid,
                        audio_bytes=wav,
                        file_name="x.wav",
                        content_type="audio/wav",
                        override=stt_layer.model_copy(update={"model": b}),
                    )
                    assert result.text == "heard-" + b
                    assert (
                        await synthesize_speech_audio(
                            company_id=cid, text="Привет", override=tts_layer
                        )
                    ).audio_bytes == pcm
                    assert calls == [("stt", b, "en"), ("tts", x, "ryan", "pcm", 16000)]
                    assert profile.overlay(
                        FlowSpeechSettings.model_validate({"tts": {"provider": "cloud_ru"}})
                    ).overrides()[1] == SpeechOverride(provider="cloud_ru")
                    calls.clear()
                    await _exercise_code_actions(first, di, wav, pcm, b)
                    assert calls == [("stt", b, "en"), ("tts", x, "ryan", "pcm", 16000)]
                    calls.clear()
                    attachment = FileRef(
                        file_id=uuid4().hex,
                        original_name="turn.wav",
                        content_type="audio/wav",
                        file_size=len(wav),
                    )
                    with patch(
                        "apps.flows.src.files.audio_input._read_persisted_audio_bytes",
                        return_value=(wav, "turn.wav", "audio/wav"),
                    ):
                        for language in (None, "ru"):
                            transcript = await transcribe_incoming_audio_files(
                                files_service=di.files_service,
                                files_data=[attachment],
                                company_id=cid,
                                language=language,
                            )
                            assert (
                                transcript
                                == f"\n[AUDIO_TRANSCRIPT original_name=turn.wav]\nheard-{a}\n[/AUDIO_TRANSCRIPT]"
                            )
                    assert calls == [("stt", a, "en"), ("stt", a, "ru")]
                    calls.clear()
                    page = await control.billing.router_project_activity(cid, "inference")
                    cancelled, = [item for item in page.items if item.state != "settled"]
                    assert cancelled.state == "reconciliation" and cancelled.endpoint == "audio/speech"
                    assert cancelled.charged_rub is None and len(page.items) == 13
                    # Edit, reload, preserve on unrelated writes, reject stale writes and reset explicitly.
                    original = await query(first, "default")
                    no_change = await revise(first, name="Renamed")
                    assert await query(first, "default") == original
                    changed = await revise(
                        first,
                        speech={
                            "stt": {"provider": "inference", "model": b},
                            "tts": {"provider": "inference", "model": y},
                        },
                    )
                    assert changed.version != no_change.version
                    assert await query(first, "sales") == {
                        "stt_provider_name": "inference",
                        "stt_model": b,
                        "tts_provider_name": "inference",
                        "tts_model": y,
                        "tts_voice": "ryan",
                    }
                    with pytest.raises(WsCommandError) as conflict:
                        await revise(first, base_version=no_change.version, speech=None)
                    assert conflict.value.error_code == "flow_version_conflict"
                    assert (await query(first, "default"))["tts_model"] == y
                    cleared = await revise(first, speech=None)
                    assert cleared.speech is None and await query(first, "default") == {}
                    assert await query(first, "sales") == {"tts_voice": "ryan"}
                    assert (await query(second, "default"))["tts_model"] == y
                    catalog = await op_voice_providers_catalog(
                        VoiceProvidersCatalogPayload(), user=user, di=voice_di
                    )
                    assert {a, b} <= set(catalog.stt_inference_models)
                    assert {x, y} <= set(catalog.tts_inference_models)
                    assert set(catalog.inference_tts_format_ids) == {"pcm", "wav"}

                    async def configure(kind, model, **options):
                        return await upsert_company_voice_provider(
                            company_id=cid,
                            kind=kind,
                            di=voice_di,
                            request=Request({"type": "http", "headers": []}),
                            payload=CompanyVoiceProviderUpsertRequest(
                                provider="inference", model=model, **options
                            ),
                        )

                    from apps.frontend.realtime.ai_providers_operations import (
                        AIProvidersCapabilityPayload,
                        op_ai_providers_capability_update,
                    )

                    await configure("stt", a, language="en")
                    await configure(
                        "tts", y, voice="serena", response_format="pcm", sample_rate=16000
                    )
                    # A separate admin request must update both runtime and the Voice view immediately.
                    for change in (
                        AIProvidersCapabilityPayload(
                            capability="voice_stt", provider="inference", model=b, language="ru",
                        ),
                        AIProvidersCapabilityPayload(
                            capability="voice_tts", provider="inference", model=y, voice="serena", sample_rate=16000,
                        ),
                    ):
                        await op_ai_providers_capability_update(change, user=user, di=frontend_di)
                    view = await list_company_voice_providers(cid, voice_di)
                    assert [(item.kind, item.model, item.response_format) for item in view.items] == [
                        ("stt", b, None), ("tts", y, "pcm"),
                    ]
                    for kind, model, options in (
                        ("tts", a, {}),
                        ("stt", y, {}),
                        ("tts", y, {"response_format": "mp3"}),
                        ("tts", y, {"sample_rate": 22222}),
                        ("stt", b, {"voice": "ryan"}),
                    ):
                        with pytest.raises(WsCommandError):
                            await configure(kind, model, **options)
                    assert (await query(first, "default"))["tts_voice"] == "serena"
                    assert (await query(first, "sales"))["tts_voice"] == "ryan"
                    assert (
                        await transcribe_audio_bytes(
                            company_id=cid,
                            audio_bytes=wav,
                            file_name="company.wav",
                            content_type="audio/wav",
                        )
                    ).text == "heard-" + b
                    await _exercise_pronunciation(voice_di, cid, spoken, pcm)
                    assert calls == [("stt", b, "ru"), ("tts", y, "serena", "pcm", 16000)]
                    calls.clear()
                    await _exercise_http_voice(voice_di, wav, pcm, "heard-" + b)
                    assert calls == [("stt", b, "ru"), ("tts", y, "serena", "pcm", 16000)]
                    calls.clear()
                    await _exercise_sync_turn(di, company, user, x, "heard-" + b, wav)
                    assert calls == [("stt", b, "ru"), ("tts", x, "ryan", "wav", 16000)]
                    calls.clear()
                    for kind in ("stt", "tts"):
                        assert await delete_company_voice_provider(cid, kind, voice_di) == {
                            "deleted": True
                        }
                    assert await query(first, "default") == {}
                    page = await control.billing.router_project_activity(cid, "inference")
                    assert len(page.items) == 19
                    assert [i.operation_id for i in page.items if i.state != "settled"] == [cancelled.operation_id]
                    operations = await RouterOperation.objects.filter(company_id=cid, project_id="inference").all()
                    assert len(operations) == 19
                    assert {(op.user_id, op.principal_id) for op in operations} == {
                        (user.user_id, f"inference:{user.user_id}")
                    }
                    rows[0].ready_until = None
                    await rows[0].save(update_fields={"ready_until"})
                    catalog = await op_voice_providers_catalog(
                        VoiceProvidersCatalogPayload(), user=user, di=voice_di
                    )
                    assert (
                        a not in catalog.stt_inference_models and b in catalog.stt_inference_models
                    )
                    with pytest.raises(httpx2.HTTPStatusError) as denied:
                        await transcribe_audio_bytes(
                            company_id=cid,
                            audio_bytes=wav,
                            file_name="x.wav",
                            content_type="audio/wav",
                            override=stt_layer,
                        )
                    assert denied.value.response.status_code == 403
                with patch.object(settings.server, "router_service_url", "http://127.0.0.1:1"):
                    with pytest.raises(httpx2.RequestError):
                        await synthesize_speech_audio(
                            company_id=cid, text="Нет маршрута", override=tts_layer
                        )
                assert not calls and process.returncode is None
    finally:
        del app.router.routes[start:]
        for row in rows:
            await row.delete()
        reset_context(token)


async def _exercise_pronunciation(di: VoiceDi, company_id: str, spoken: list[str], pcm: bytes) -> None:
    from apps.voice.api.company_pronunciation_rules import (
        PronunciationRuleTestRequest,
        create_company_pronunciation_rule,
        delete_company_pronunciation_rule,
    )
    from apps.voice.api.company_pronunciation_rules import (
        test_company_pronunciation_rules as preview,
    )
    from core.clients.tts_pronunciation.models import PronunciationRuleWrite

    rule = await create_company_pronunciation_rule(
        company_id, PronunciationRuleWrite(
            kind="alias", pattern="калибровка", replacement="проверка", providers=["inference"], voices=["serena"],
        ), di,
    )
    request = PronunciationRuleTestRequest(text="калибровка", voice="serena")
    try:
        local = await preview(company_id, request, di)
        assert local.changed and local.transformed == "проверка"
        for change in ({"provider": "cloud_ru"}, {"voice": "ryan"}):
            other = await preview(company_id, request.model_copy(update=change), di)
            assert not other.changed and other.transformed == request.text
        before = len(spoken)
        audio = await synthesize_speech_audio(company_id=company_id, text=request.text)
        assert audio.audio_bytes == pcm and spoken[before:] == [local.transformed]
    finally:
        await delete_company_pronunciation_rule(company_id, rule.pronunciation_rule_id, di)
    assert not (await preview(company_id, request, di)).changed


async def _exercise_http_voice(di: VoiceDi, wav: bytes, pcm: bytes, expected: str) -> None:
    from apps.voice.api.synthesize import synthesize_router
    from apps.voice.api.transcribe import transcribe_router
    from core.di.state import set_app_di
    from tests.fixtures.clients import asgi_client

    api = FastAPI()
    api.include_router(transcribe_router)
    api.include_router(synthesize_router)
    set_app_di(api, di)
    async with asgi_client(api, timeout=10) as client:
        transcript = await client.post(
            "/api/v1/transcribe", files={"file": ("meeting.wav", wav, "audio/wav")}
        )
        assert transcript.status_code == 200
        assert transcript.json() == {"text": expected, "provider": "inference"}
        audio = await client.post("/api/v1/synthesize", json={"text": "Ответ"})
        assert audio.status_code == 200 and audio.content == pcm
        assert audio.headers["x-voice-provider"] == "inference"


async def _exercise_sync_turn(
    di: FlowsDi, company: Company, speaker: User, model: str, expected_text: str, wav: bytes
) -> None:
    """The room's caller is unrelated to the speaker. Replay must reuse the billed WAV."""
    from livekit import rtc

    from apps.sync.models.call import SyncCall
    from apps.sync.services.employee_room import EmployeeRoom, _Capture
    from apps.sync.services.employee_speech import EmployeeAnswer

    call = SyncCall(
        call_id=uuid4().hex, company_id=company.company_id, channel_id=uuid4().hex,
        mode="group", call_type="audio", created_by_user_id=speaker.user_id, status="active",
    )
    participant = Mock(spec=rtc.RemoteParticipant, sid="speaker")
    employee = User(user_id="meeting-employee", name="Employee")
    capture = _Capture(Mock(spec=rtc.RemoteTrackPublication, sid="mic"), uuid4().hex, False, 0, None)
    answer = EmployeeAnswer("Ответ", SpeechOverride(provider="inference", model=model, voice="ryan"), 0)
    unrelated = Context(user=employee, active_company=company, channel="test")
    token = set_context(unrelated)
    try:
        with (
            patch("apps.sync.services.employee_room.rtc.Room") as rtc_room,
            patch.object(EmployeeRoom, "_check", return_value=(company, call)),
            patch.object(EmployeeRoom, "_state"),
            patch.object(EmployeeRoom, "_record", return_value=bytes(32000)),
            patch.object(EmployeeRoom, "_play", side_effect=[TimeoutError(), None]) as play,
            patch("apps.sync.services.employee_room.ask_employee", return_value=answer) as ask,
        ):
            room = EmployeeRoom(di.redis_client, call, employee)
            rtc_room.return_value.remote_participants = {speaker.user_id: participant}
            await room._answer(company, speaker, participant, capture)
            assert get_context() is unrelated
            reply = room._replayable()
            assert reply is not None and reply.audio == wav
            await room._answer(company, speaker, participant, reply)
            assert get_context() is unrelated
            ask.assert_awaited_once()
            assert ask.await_args is not None and ask.await_args.args[1].text == expected_text
            assert [event.args for event in play.await_args_list] == [(wav,), (wav,)]
    finally:
        reset_context(token)


async def _exercise_code_actions(
    flow_id: str,
    di: FlowsDi,
    wav: bytes,
    pcm: bytes,
    stt: str,
) -> None:
    execution = capability_execution_context(workflow_state(flow_id=flow_id, branch_id="sales"))
    files = di.files_service
    actions = DocumentOperations(
        documents_client=DocumentsClient(di.service_client),
        data_table_service=di.data_table_service,
        files_service=files,
        text_transform_service=TextTransformService(di.llm_runtime),
        authz_service=di.authz_service,
        redis_client=di.redis_client,
        llm_runtime=di.llm_runtime,
        image_gen=di.image_gen,
    )

    async def call(name, **kwargs):
        request = CapabilityCallRequest(name=name, context=execution, kwargs=kwargs)
        return (
            await actions.invoke(
                CapabilityCallRequest.model_validate_json(request.model_dump_json())
            )
        ).result

    source = await files.create(
        build_file_create_spec(
            source_kind=FileSourceKind.GENERATED_EPHEMERAL, source_ref=FileSourceRef()
        ),
        wav,
        original_name="speech.wav",
        content_type="audio/wav",
    )
    try:
        with patch(
            "core.context.capability.get_membership_revocation_registry",
            return_value=MembershipRevocationRegistry(di.redis_client),
        ):
            assert await call("voice.transcribe_audio", file_id=source.file_id, model=stt) == {
                "text": "heard-" + stt
            }
            result = require_json_object(
                await call("voice.synthesize_speech", text="Ответ"), "voice.synthesize_speech"
            )
        response = await files.get(str(result["file_id"]))
        try:
            assert response.content_type == "audio/L16"
            assert (
                await files.read_bytes(response, SystemPrincipal(company_id=execution.company_id))
                == pcm
            )
        finally:
            _ = await files.delete(response.file_id)
    finally:
        _ = await files.delete(source.file_id)


@pytest.fixture
def snapshot_access(control: RouterControl, authz_service: AuthzService) -> RouterApplicationAccess:
    deployment = RouterDeployment(
        service_token=SecretStr(TEST_ROUTER_CONTROL_TOKEN), network="test", inference_project="inference",
    )
    return RouterApplicationAccess(authz_service, control, deployment, get_settings().llm, ProxyConfig())


@pytest.fixture
async def snapshot_company(
    emulator_server: EmulatorServer, snapshot_access: RouterApplicationAccess, system_user_id: str, authz_service: AuthzService,
) -> AsyncIterator[str]:
    cid = (await admission(system_user_id)).company_id
    company, user = await Company.get(cid), await User.get(system_user_id)
    assert company and user
    await sync_company_member_roles(authz_service, company_id=cid, user_id=system_user_id, roles=["owner"])
    await BillingResourcePrice.replace_catalog(cid, {
        "stt": {"inference": 0.0}, "tts": {"inference": 0.001}, "vad": {"inference": 0.0},
        "embedding": {"*": 0.0}, "rerank": {"*": 0.0},
    })
    app = emulator_server.app
    start = len(app.router.routes)
    app.add_api_route("/control/{action}", RouterControlHttp(snapshot_access).handle, methods=["POST"])
    token = set_context(Context(user=user, active_company=company, channel="test"))
    try:
        yield cid
    finally:
        reset_context(token)
        del app.router.routes[start:]


@pytest.mark.slow
@pytest.mark.timeout(420)
async def test_router_embedding_snapshot(
    live_embedding_model: InferenceTextModelEntry, snapshot_company: str, router_executable: Path,
    emulator_server: EmulatorServer, control: RouterControl, monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _retrieval_snapshot("embedding", live_embedding_model, snapshot_company, router_executable, emulator_server, control, monkeypatch)


@pytest.mark.slow
@pytest.mark.timeout(420)
async def test_router_rerank_snapshot(
    live_rerank_model: InferenceTextModelEntry, snapshot_company: str, router_executable: Path,
    emulator_server: EmulatorServer, control: RouterControl, monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _retrieval_snapshot("rerank", live_rerank_model, snapshot_company, router_executable, emulator_server, control, monkeypatch)


async def _retrieval_snapshot(
    kind: Literal["embedding", "rerank"], entry: InferenceTextModelEntry, cid: str, router_executable: Path,
    emulator_server: EmulatorServer, control: RouterControl, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One exact snapshot at a time, including warmup, real inference and settlement."""
    from apps.inference.http import execute
    from apps.inference.model_ops import prepare_placement, renew_ready
    from apps.inference.runtime import Runtime

    cfg = InferenceInfraConfig(accelerator="cpu", backend="transformers")
    runtime = Runtime(cfg, permit_public_key=TEST_PERMIT_PUBLIC, warmup_key=SecretStr(TEST_WARMUP_PRIVATE), replica_token=SecretStr(TEST_ROUTER_INFERENCE_TOKEN))
    settings = get_settings()
    app, origin = emulator_server.app, emulator_server.origin
    requests: list[str] = []

    async def dispatch(method: str, request: Request) -> Response:
        requests.append(method)
        return await execute(method, request, runtime)

    @app.get("/health")
    async def replica_health() -> dict[str, str]:
        return build_health_payload(settings)

    app.add_api_route("/v1/{method:path}", dispatch, methods=["POST"])
    row = await InferenceModel.objects.create(instance=InferenceModel(
        model_id=str(uuid4()), kind=kind, api_model_id=f"{kind}-{uuid4().hex}",
        hf_model_id=entry.hf_model_id, params=inference_entry_params(entry),
        status="downloading", generation=uuid4().hex,
    ))
    renewal = asyncio.create_task(renew_ready(runtime))
    try:
        async with runtime.serving(), running_router(router_executable, origin + "/control", replica=origin) as (url, _):
            monkeypatch.setattr(settings.server, "router_service_url", url.removesuffix("/v1"))
            await prepare_placement(runtime, row)
            ready = await InferenceModel.require(row.model_id)
            assert ready.routable, (ready.status, ready.error)
            assert ready.artifact_digest and len(ready.artifact_digest) == 64
            assert ready.artifact_revision == entry.revision
            assert not (await control.billing.router_project_activity(cid, "inference")).items
            method = "embeddings" if kind == "embedding" else "rerank"
            assert requests == [method]
            resident, = map(id, runtime.residents.values())
            if kind == "embedding":
                vectors = await invoke("embeddings", {"model": row.api_model_id, "input": ["Paris", "France"]}, timeout=90)
                assert vectors.status_code == 200, vectors.text
                assert [(v["index"], len(v["embedding"])) for v in vectors.json()["data"]] == [(0, 1024), (1, 1024)]
            else:
                ranking = await invoke("rerank", {
                    "model": row.api_model_id, "query": "What is the capital of France?",
                    "passages": ["Bananas are yellow.", "Paris is the capital of France."],
                }, timeout=90)
                assert ranking.status_code == 200, ranking.text
                irrelevant, relevant = ranking.json()["scores"]
                assert relevant > irrelevant
            assert requests == [method, method]
            assert set(runtime.profiles) == {(row.api_model_id, row.generation)}
            assert list(map(id, runtime.residents.values())) == [resident]
            receipt, = (await control.billing.router_project_activity(cid, "inference")).items
            assert receipt.endpoint == method and receipt.state == "settled" and receipt.held_rub == 0
    finally:
        renewal.cancel()
        await asyncio.gather(renewal, return_exceptions=True)
        await row.delete()


@pytest.mark.network
@pytest.mark.slow
@pytest.mark.timeout(720)
async def test_router_speech_snapshots(
    snapshot_access: RouterApplicationAccess, inference_dsn: str | None,
    live_speech_ready, live_vad_model: str, live_stack: LiveStack, snapshot_company: str,
    router_executable: Path, emulator_server: EmulatorServer, control: RouterControl, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Real audio handoff, cancellation and settlement on the stack's single CPU slot."""
    cid = snapshot_company
    replica = live_stack.http("inference")
    log = Path(live_stack.manifest.require("inference").log_file)

    def audio_events() -> list[tuple[str, str, str]]:
        prefix = f"audio-event {cid} "
        events = []
        for line in log.read_text().splitlines():
            if line.startswith(prefix):
                method, attempt, state = line.removeprefix(prefix).split()
                events.append((method, attempt, state))
        return events

    settings = get_settings()
    async with inference_router(router_executable, emulator_server.origin, snapshot_access, inference_dsn, replica=replica) as (url, _):
        monkeypatch.setattr(settings.server, "router_service_url", url.removesuffix("/v1"))
        placed: dict[str, InferenceModel] = {}
        stt_entry, tts_entry = live_speech_ready
        for kind, name in (("stt", stt_entry.api_model_id), ("tts", tts_entry.api_model_id),
                           ("vad", live_vad_model)):
            audio_row = await InferenceModel.by_api_model_id(name)
            assert audio_row and audio_row.kind == kind and audio_row.routable
            assert audio_row.artifact_digest and len(audio_row.artifact_digest) == 64
            assert audio_row.artifact_revision and audio_row.artifact_revision != "test"
            placed[audio_row.kind] = audio_row
        stt, tts = placed["stt"], placed["tts"]
        # Interrupt an active decoder. The following generation must reuse the same weights.
        long_text = "Очень длинное сообщение. " * 80
        interrupted = asyncio.create_task(invoke("audio/speech", {
            "model": tts.api_model_id, "input": long_text, "response_format": "wav",
        }, timeout=120))
        try:
            async with asyncio.timeout(10):
                while not audio_events():
                    assert not interrupted.done()
                    await asyncio.sleep(0.01)
            (method, attempt, state), = audio_events()
            assert (method, state) == ("audio/speech", "started")
            assert interrupted.cancel()
            with pytest.raises(asyncio.CancelledError):
                await interrupted
            async with asyncio.timeout(10):
                while len(audio_events()) < 2:
                    await asyncio.sleep(0.01)
            assert audio_events()[1] == ("audio/speech", attempt, "cancelled")
        finally:
            if not interrupted.done():
                _ = interrupted.cancel()
                _ = await asyncio.gather(interrupted, return_exceptions=True)
        phrase = "Проверка распознавания русской речи."
        speech = await invoke("audio/speech", {
            "model": tts.api_model_id, "input": phrase, "response_format": "wav",
        }, timeout=240)
        assert speech.status_code == 200 and speech.content.startswith(b"RIFF")
        monkeypatch.setattr(require_voice_resolver().voice.stt.inference, "enabled", True)
        files = MediaTranscriber(
            company_id=cid, speech_override=SpeechOverride(provider="inference", model=stt.api_model_id, language="ru"),
        )
        video = await asyncio.to_thread(mp4_with_audio, speech.content)
        heard = await files.transcribe_audio(audio_bytes=speech.content, file_name="speech.wav", content_type="audio/wav")
        recorded = await files.transcribe_video(video_bytes=video, file_name="recording.mp4")
        silence = await invoke("audio/vad", {"model": placed["vad"].api_model_id, "sample_rate": 16000},
                               audio=bytes(32000), timeout=90)
        assert silence.status_code == 200, silence.text
        assert silence.json()["segments"] == []
        for result in (heard, recorded):
            assert result.language == "ru" and result.provider == "inference"
            text = result.text.casefold()
            assert "проверка" in text and "реч" in text, text
        endpoints = ["audio/speech", "audio/transcriptions", "audio/transcriptions", "audio/vad"]
        completed_audio = [method for method, _, state in audio_events() if state == "completed"]
        assert sorted(completed_audio) == endpoints
        for kind in ("tts", "stt", "vad"):
            model = placed[kind]
            assert (await InferenceModel.require(model.model_id)).generation == model.generation
        page = await control.billing.router_project_activity(cid, "inference")
        settled = [item for item in page.items if item.state == "settled"]
        assert sorted(item.endpoint for item in settled) == endpoints
        assert all(item.held_rub == 0 for item in settled)
        uncertain, = [item for item in page.items if item.state != "settled"]
        assert uncertain.endpoint == "audio/speech" and uncertain.state == "reconciliation"
        assert uncertain.charged_rub is None and uncertain.held_rub == Decimal("0.001") * len(long_text)
        assert await UsageRecord.by_span_and_rule(uncertain.operation_id, "router:inference") is None
        completed, = [item for item in settled if item.endpoint == "audio/speech"]
        assert completed.charged_rub == Decimal("0.001") * len(phrase)
        usage = await UsageRecord.by_span_and_rule(completed.operation_id, "router:inference")
        assert usage and usage.quantity == len(phrase)
