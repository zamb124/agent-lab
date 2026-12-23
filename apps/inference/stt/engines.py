"""Движок для локального STT в inference.

Router задаёт явное имя модели и поколение. Адаптер получает проверенную ревизию.

Backend выбирается полем ``entry.backend``:

* ``gigaam`` — модели семейства ``ai-sage/GigaAM-v3`` (remote code
  ``modeling_gigaam.GigaAMModel`` через ``trust_remote_code``: конструируется
  напрямую на CPU с ручной заливкой ``pytorch_model.bin`` — обход meta-device
  инициализации transformers>=5; метод ``model.transcribe(file)`` с временным
  WAV-файлом).
* ``huggingface_ctc`` — generic CTC-модели через ``AutoModelForCTC`` +
  ``AutoProcessor`` (например wav2vec2).
* ``whisper`` — Whisper-семейство через ``AutoModelForSpeechSeq2Seq``.

Адаптеры лениво кэшируют веса по ``(hf_model_id, revision)``. Никаких
хардкодов конкретных моделей в коде — всё из ``cfg.stt_models``.
"""

from __future__ import annotations

import io
import os
import sys
import tempfile
import time
import wave
from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import (
    ClassVar,
    Generic,
    Literal,
    NamedTuple,
    Protocol,
    TypeAlias,
    TypedDict,
    TypeVar,
    cast,
    override,
)

import soundfile as sf
import torch
from pydantic import BaseModel, ConfigDict
from transformers import (
    AutoConfig,
    AutoModelForCTC,
    AutoModelForSpeechSeq2Seq,
    AutoProcessor,
    PreTrainedConfig,
    pipeline,
)
from transformers.dynamic_module_utils import get_class_from_dynamic_module  # pyright: ignore[reportUnknownVariableType] — стабы transformers не типизируют dynamic_module_utils
from transformers.utils.hub import cached_file  # pyright: ignore[reportUnknownVariableType] — стабы transformers не типизируют utils.hub

from apps.inference.catalog import ModelCatalog
from apps.inference.scheduler import check_cancelled
from apps.inference.shared import require_cuda_when_selected
from core.config.models import (
    GIGAAM_CODE_REVISION,
    InferenceInfraConfig,
    InferenceSTTModelEntry,
)
from core.logging import get_logger
from core.websocket import WsCommandError

logger = get_logger(__name__)

STTBackend: TypeAlias = Literal["gigaam", "huggingface_ctc", "whisper"]
STTModelCacheKey: TypeAlias = tuple[str, str]
STTModelDTypeName: TypeAlias = Literal["float16", "float32"]
ModelT = TypeVar("ModelT")


class GigaAMIncompatibleKeys(NamedTuple):
    missing_keys: list[str]
    unexpected_keys: list[str]


class GigaAMModel(Protocol):
    def eval(self) -> "GigaAMModel": ...
    def to(self, device: str) -> "GigaAMModel": ...

    def load_state_dict(
        self, state_dict: Mapping[str, torch.Tensor], strict: bool = True
    ) -> GigaAMIncompatibleKeys: ...

    def transcribe(self, wav_path: str) -> str: ...


class CTCProcessorBatch(Protocol):
    input_values: torch.Tensor

    def get(self, key: Literal["attention_mask"]) -> torch.Tensor | None: ...


class CTCProcessor(Protocol):
    def __call__(
        self,
        audio: Sequence[float],
        *,
        sampling_rate: int,
        return_tensors: Literal["pt"],
        padding: Literal[True],
    ) -> CTCProcessorBatch: ...

    def batch_decode(self, token_ids: torch.Tensor) -> Sequence[str]: ...


class CTCModelOutput(Protocol):
    logits: torch.Tensor


class CTCModel(Protocol):
    def to(self, device: str) -> "CTCModel": ...

    def eval(self) -> "CTCModel": ...

    def __call__(
        self,
        *,
        input_values: torch.Tensor,
        attention_mask: torch.Tensor | None,
    ) -> CTCModelOutput: ...


@dataclass(frozen=True, slots=True)
class CTCBundle:
    processor: CTCProcessor
    model: CTCModel


class WhisperTokenizer(Protocol): ...


class WhisperFeatureExtractor(Protocol): ...


class WhisperProcessor(Protocol):
    tokenizer: WhisperTokenizer
    feature_extractor: WhisperFeatureExtractor


class WhisperModel(Protocol):
    def to(self, device: str) -> "WhisperModel": ...


class WhisperPipelineInput(TypedDict):
    raw: list[float]
    sampling_rate: int


class WhisperGenerateKwargs(TypedDict):
    language: str


class WhisperPipelineResult(TypedDict):
    text: str


class WhisperASRPipeline(Protocol):
    def __call__(
        self,
        audio: WhisperPipelineInput,
        *,
        generate_kwargs: WhisperGenerateKwargs | None = None,
    ) -> WhisperPipelineResult: ...


class _ProcessorLoader[T](Protocol):
    def __call__(self, hf_model_id: str, *, revision: str | None, token: str | None) -> T: ...


def _auto_processor[T](result_type: type[T]) -> _ProcessorLoader[T]:
    _ = result_type
    return cast(_ProcessorLoader[T], AutoProcessor.from_pretrained)


class CTCModelLoader(Protocol):
    def __call__(
        self,
        hf_model_id: str,
        *,
        revision: str | None,
        token: str | None,
        dtype: STTModelDTypeName,
        low_cpu_mem_usage: bool,
    ) -> CTCModel: ...


class WhisperModelLoader(Protocol):
    def __call__(
        self,
        hf_model_id: str,
        *,
        revision: str | None,
        token: str | None,
        dtype: STTModelDTypeName,
        low_cpu_mem_usage: bool,
    ) -> WhisperModel: ...


class ASRPipelineFactory(Protocol):
    def __call__(
        self,
        task: Literal["automatic-speech-recognition"],
        *,
        model: WhisperModel,
        tokenizer: WhisperTokenizer,
        feature_extractor: WhisperFeatureExtractor,
        device: str,
    ) -> WhisperASRPipeline: ...


class STTTranscriptionInput(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    audio_bytes: bytes
    model: str
    language: str | None = None


def _stt_model_dtype_name(device: str) -> STTModelDTypeName:
    if device.strip().lower().startswith("cuda"):
        return "float16"
    return "float32"


def _decode_audio_to_floats(audio_bytes: bytes) -> tuple[list[float], int]:
    """Декод контейнера через soundfile (wav/mp3/ogg/flac). Неизвестный контейнер — ошибка.

    ``soundfile`` лежит в группе ``rag`` и является обязательной зависимостью
    inference. Сырой PCM без заголовка не принимается.
    """
    if not audio_bytes:
        raise ValueError("STT: empty audio data")
    try:
        buf = io.BytesIO(audio_bytes)
        data, sr = sf.read(buf, dtype="float32", always_2d=False)
    except (RuntimeError, ValueError) as exc:
        raise ValueError(
            "STT: container is not recognized (need WAV/FLAC/OGG/MP3)."
        ) from exc
    if data.ndim == 2:
        data = data.mean(axis=1)
    return [float(sample) for sample in data], int(sr)


def _write_temp_wav(floats: list[float], sample_rate: int) -> str:
    """Сохраняет PCM-16 WAV во временный файл и возвращает путь."""
    fd, path = tempfile.mkstemp(suffix=".wav", prefix="stt_in_")
    os.close(fd)
    pcm16 = bytearray()
    for f in floats:
        v = max(-1.0, min(1.0, f))
        pcm16 += int(v * 32767).to_bytes(2, "little", signed=True)
    with wave.open(path, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(bytes(pcm16))
    return path


class _BaseSTTAdapter(Generic[ModelT], ABC):
    backend: ClassVar[STTBackend]

    def __init__(self, cfg: InferenceInfraConfig, device: str) -> None:
        self._cfg: InferenceInfraConfig = cfg
        self._device: str = device

    @abstractmethod
    def load(self, hf_model_id: str, revision: str | None) -> ModelT:
        raise NotImplementedError

    @abstractmethod
    def transcribe(self, model_obj: ModelT, audio_bytes: bytes, language: str | None) -> str:
        raise NotImplementedError


GIGAAM_SHORTFORM_MAX_SECONDS = 25.0
GIGAAM_WINDOW_SECONDS = 24.0


def _unlink_temp_wav(wav_path: str) -> None:
    try:
        os.unlink(wav_path)
    except OSError as exc:
        logger.info(
            "inference_stt_temp_wav_unlink_failed",
            path=wav_path,
            error=str(exc),
        )


def _transcribe_gigaam_wav(model_obj: GigaAMModel, floats: list[float], sample_rate: int) -> str:
    wav_path = _write_temp_wav(floats, sample_rate)
    try:
        text = model_obj.transcribe(wav_path)
    finally:
        _unlink_temp_wav(wav_path)
    return str(text).strip()


class _GigaAMAdapter(_BaseSTTAdapter[GigaAMModel]):
    backend: ClassVar[STTBackend] = "gigaam"

    @override
    def load(self, hf_model_id: str, revision: str | None) -> GigaAMModel:
        require_cuda_when_selected(self._device)
        logger.info(
            "inference.stt.gigaam.hf.revision.device",
            hf=hf_model_id,
            revision=revision,
            device=self._device,
        )
        started = time.monotonic()
        # transformers>=5 конструирует модели на meta-device безусловно;
        # modeling_gigaam собирает FeatureExtractor через hydra и падает на
        # смешении cpu/meta-тензоров (torchaudio melscale_fbanks). Поэтому
        # класс конструируется напрямую на CPU, веса заливаются вручную.
        if hf_model_id != "ai-sage/GigaAM-v3" or revision != GIGAAM_CODE_REVISION:
            raise ValueError("Unsupported GigaAM artifact")
        if sys.platform == "darwin" and self._device == "cpu":
            # oneDNN cannot construct the RNNT decoder LSTM on macOS arm64.
            # Configure once at load time. Toggling global flags per request races with other workers.
            torch.backends.mkldnn.enabled = False
        config: PreTrainedConfig = AutoConfig.from_pretrained(  # pyright: ignore[reportUnknownVariableType, reportUnknownMemberType] — remote-конфиг не типизирован
            hf_model_id,
            revision=revision,
            trust_remote_code=True,
            token=self._cfg.hf_token,
        )
        model_cls = get_class_from_dynamic_module(
            "modeling_gigaam.GigaAMModel",
            hf_model_id,
            revision=revision,
            token=self._cfg.hf_token,
        )
        model = cast(GigaAMModel, model_cls(config))
        weights_path = cached_file(
            hf_model_id,
            "pytorch_model.bin",
            revision=revision,
            token=self._cfg.hf_token,
        )
        if weights_path is None:
            raise RuntimeError(
                f"inference STT: {hf_model_id}@{revision}: pytorch_model.bin missing in repository"
            )
        state_dict: Mapping[str, torch.Tensor] = torch.load(  # pyright: ignore[reportAny] — torch.load возвращает Any
            weights_path, map_location="cpu", weights_only=True, mmap=True
        )
        _ = model.load_state_dict(state_dict)
        model = model.to(self._device).eval()
        logger.info("inference.stt.gigaam.s", hf_model_id=hf_model_id, value_1=time.monotonic() - started)
        return model

    @override
    def transcribe(self, model_obj: GigaAMModel, audio_bytes: bytes, language: str | None) -> str:
        _ = language
        floats, decoded_sample_rate = _decode_audio_to_floats(audio_bytes)
        if len(floats) == 0:
            raise ValueError("STT: empty audio data")
        sample_rate = decoded_sample_rate  # GigaAM resamples the WAV using its original header.
        duration_seconds = len(floats) / float(sample_rate)
        if duration_seconds <= GIGAAM_SHORTFORM_MAX_SECONDS:
            return _transcribe_gigaam_wav(model_obj, floats, sample_rate)
        window_samples = int(GIGAAM_WINDOW_SECONDS * sample_rate)
        if window_samples <= 0:
            raise ValueError("GigaAM: window size must be > 0")
        pieces: list[str] = []
        offset = 0
        while offset < len(floats):
            check_cancelled()
            chunk = floats[offset : offset + window_samples]
            if len(chunk) == 0:
                raise ValueError("GigaAM: empty PCM window")
            piece = _transcribe_gigaam_wav(model_obj, chunk, sample_rate)
            if piece != "":
                pieces.append(piece)
            offset += window_samples
        return " ".join(pieces)


class _HuggingfaceCTCAdapter(_BaseSTTAdapter[CTCBundle]):
    backend: ClassVar[STTBackend] = "huggingface_ctc"

    @override
    def load(self, hf_model_id: str, revision: str | None) -> CTCBundle:
        require_cuda_when_selected(self._device)
        logger.info(
            "inference.stt.huggingface_ctc.hf.revision.device",
            hf=hf_model_id,
            revision=revision,
            device=self._device,
        )
        started = time.monotonic()
        load_processor = _auto_processor(CTCProcessor)
        load_model = cast(CTCModelLoader, AutoModelForCTC.from_pretrained)
        processor = load_processor(hf_model_id, revision=revision, token=self._cfg.hf_token)
        model = load_model(
            hf_model_id,
            revision=revision,
            token=self._cfg.hf_token,
            dtype=_stt_model_dtype_name(self._device),
            low_cpu_mem_usage=True,
        )
        _ = model.to(self._device)
        _ = model.eval()
        logger.info("inference.stt.huggingface_ctc.s", hf_model_id=hf_model_id, value_1=time.monotonic() - started)
        return CTCBundle(processor=processor, model=model)

    @override
    def transcribe(self, model_obj: CTCBundle, audio_bytes: bytes, language: str | None) -> str:
        _ = language
        processor = model_obj.processor
        model = model_obj.model
        floats, sr = _decode_audio_to_floats(audio_bytes)
        inputs = processor(floats, sampling_rate=sr, return_tensors="pt", padding=True)
        input_values = inputs.input_values.to(self._device)
        attn = inputs.get("attention_mask")
        if attn is not None:
            attn = attn.to(self._device)
        with torch.no_grad():
            logits = model(input_values=input_values, attention_mask=attn).logits
        ids = logits.argmax(dim=-1)
        decoded = processor.batch_decode(ids)
        if not decoded:
            return ""
        return decoded[0].strip()


class _WhisperAdapter(_BaseSTTAdapter[WhisperASRPipeline]):
    backend: ClassVar[STTBackend] = "whisper"

    @override
    def load(self, hf_model_id: str, revision: str | None) -> WhisperASRPipeline:
        require_cuda_when_selected(self._device)
        logger.info(
            "inference.stt.whisper.hf.revision.device",
            hf=hf_model_id,
            revision=revision,
            device=self._device,
        )
        started = time.monotonic()
        load_processor = _auto_processor(WhisperProcessor)
        load_model = cast(WhisperModelLoader, AutoModelForSpeechSeq2Seq.from_pretrained)
        pipeline_factory = cast(ASRPipelineFactory, pipeline)
        processor = load_processor(hf_model_id, revision=revision, token=self._cfg.hf_token)
        model = load_model(
            hf_model_id,
            revision=revision,
            token=self._cfg.hf_token,
            dtype=_stt_model_dtype_name(self._device),
            low_cpu_mem_usage=True,
        )
        _ = model.to(self._device)
        pipe = pipeline_factory(
            "automatic-speech-recognition",
            model=model,
            tokenizer=processor.tokenizer,
            feature_extractor=processor.feature_extractor,
            device=self._device,
        )
        logger.info("inference.stt.whisper.s", hf_model_id=hf_model_id, value_1=time.monotonic() - started)
        return pipe

    @override
    def transcribe(self, model_obj: WhisperASRPipeline, audio_bytes: bytes, language: str | None) -> str:
        floats, sr = _decode_audio_to_floats(audio_bytes)
        audio: WhisperPipelineInput = {"raw": floats, "sampling_rate": sr}
        generate_kwargs: WhisperGenerateKwargs | None = None
        if language is not None:
            generate_kwargs = {"language": language}
        result = model_obj(audio, generate_kwargs=generate_kwargs)
        return result["text"].strip()


class LocalSTTEngine:
    """Multi-backend STT-движок: модели и их параметры — из ``ModelCatalog``."""

    def __init__(self, cfg: InferenceInfraConfig, catalog: ModelCatalog) -> None:
        self._cfg: InferenceInfraConfig = cfg
        self._catalog: ModelCatalog = catalog
        self._device: str = "cpu"
        self._gigaam_models: dict[STTModelCacheKey, GigaAMModel] = {}
        self._ctc_models: dict[STTModelCacheKey, CTCBundle] = {}
        self._whisper_pipelines: dict[STTModelCacheKey, WhisperASRPipeline] = {}

    def setup(self, device: str | None) -> None:
        self._device = device or "cpu"

    def _resolve_entry(self, requested_api_model_id: str) -> InferenceSTTModelEntry:
        entry = self._catalog.find_entry("stt", requested_api_model_id)
        if entry is None:
            raise WsCommandError(
                "unprocessable",
                f"STT: unknown model {requested_api_model_id!r}",
                error_code="ws_invalid_payload",
                error_params={
                    "reason": "unknown_stt_model",
                    "model": requested_api_model_id,
                    "allowed": self._catalog.api_model_ids("stt"),
                },
            )
        return entry

    def _cache_key(self, entry: InferenceSTTModelEntry) -> STTModelCacheKey:
        return entry.hf_model_id, entry.revision or ""

    def _transcribe_entry(
        self,
        entry: InferenceSTTModelEntry,
        audio_bytes: bytes,
        language: str | None,
    ) -> str:
        cache_key = self._cache_key(entry)
        if entry.backend == "gigaam":
            adapter = _GigaAMAdapter(self._cfg, self._device)
            model = self._gigaam_models.get(cache_key)
            if model is None:
                model = adapter.load(entry.hf_model_id, entry.revision)
                self._gigaam_models[cache_key] = model
            return adapter.transcribe(model, audio_bytes, language)
        if entry.backend == "huggingface_ctc":
            adapter = _HuggingfaceCTCAdapter(self._cfg, self._device)
            model = self._ctc_models.get(cache_key)
            if model is None:
                model = adapter.load(entry.hf_model_id, entry.revision)
                self._ctc_models[cache_key] = model
            return adapter.transcribe(model, audio_bytes, language)
        adapter = _WhisperAdapter(self._cfg, self._device)
        model = self._whisper_pipelines.get(cache_key)
        if model is None:
            model = adapter.load(entry.hf_model_id, entry.revision)
            self._whisper_pipelines[cache_key] = model
        return adapter.transcribe(model, audio_bytes, language)

    def transcribe_batch(self, items: list[STTTranscriptionInput]) -> list[str]:
        results: list[str] = []
        for item in items:
            check_cancelled()
            audio_bytes = item.audio_bytes
            requested_model = item.model
            language = item.language
            started = time.monotonic()

            entry = self._resolve_entry(requested_model)
            text = self._transcribe_entry(entry, audio_bytes, language)
            results.append(text)
            logger.info(
                "inference.stt.model.backend.chars.duration",
                model=requested_model,
                backend=entry.backend,
                chars=len(text),
                duration=time.monotonic() - started,
            )
        return results
