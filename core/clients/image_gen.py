"""Универсальный клиент генерации/редактирования изображений поверх core.ai.

``generate`` резолвит ``AICapability.IMAGE_GEN``, ``edit`` —
``AICapability.IMAGE_EDIT`` (image input + image output в каталоге).

Контракт — ``ImageGenSpec`` (union-параметры разных image API: prompt, references,
geometry, формат, seed/mask). Клиент резолвит модель через ``core.ai.resolver``,
выбирает транспорт по провайдеру и валидирует set-параметры по таблице
``_TRANSPORT_SUPPORTED_PARAMETERS``: неподдерживаемый параметр — явная ошибка,
молчаливого дропа нет.

Транспорты:

- ``images`` — подписанный запрос Router к Images API, ответ в Base64.
- ``google_native`` — ``POST {model}:generateContent``:
  ``generationConfig.imageConfig`` = aspectRatio/imageSize, refs — ``inlineData``. Ключом владеет Router.
- ``openai_chat`` — ``LLMClient.chat`` с ``extra_body.modalities`` и
  ``extra_body.image_config`` (OpenRouter-совместимая проекция).
"""

from __future__ import annotations

import base64
import re
from io import BytesIO
from typing import ClassVar, Literal, Protocol

import httpx2
from a2a.helpers.proto_helpers import get_message_text
from a2a.types import Message, Part, Role
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, model_validator

from core.ai.llm_config import router_connection_id
from core.ai.models import ResolvedAIModel
from core.ai.platform_config import require_ai_platform
from core.ai.providers import AICapability
from core.ai.providers.specs import PROVIDER_OPENROUTER
from core.ai.requirements import AIRequestRequirements, AISelection
from core.ai.resolver import resolve_ai_model
from core.ai.router_flow import RouterTurn
from core.ai.runtime import LLMRuntime
from core.clients.llm.messages import build_a2a_message
from core.config.llm_openai_compat import (
    collect_provider_api_keys,
    llm_provider_block,
    resolve_provider_openai_v1_base_url,
)
from core.config.models import ImageGenConfig, parse_image_gen_model
from core.files.create_spec import FileCreateSpec, FileSourceKind, FileSourceRef
from core.files.file_ref import stored_file_ref
from core.files.object_store.principals import SystemPrincipal
from core.files.reader import FileReader
from core.files.registry import build_file_create_spec
from core.logging import get_logger
from core.models.base import StrictBaseModel
from core.types import JsonObject

logger = get_logger(__name__)

ImageGenTransport = Literal["google_native", "openai_chat", "images"]

_IMAGE_GEN_MAX_REFERENCES = 14

_FILE_ID_RE: re.Pattern[str] = re.compile(r"file_([a-f0-9]{12})")

_OUTPUT_FORMAT_CONTENT_TYPE: dict[str, str] = {
    "png": "image/png",
    "jpeg": "image/jpeg",
    "webp": "image/webp",
}

# Set-параметры ImageGenSpec, которые транспорт умеет честно исполнить.
# Параметр вне таблицы — unsupported_parameter, а не молчаливый дроп.
_TRANSPORT_SUPPORTED_PARAMETERS: dict[ImageGenTransport, frozenset[str]] = {
    "images": frozenset({"count", "aspect_ratio", "image_size", "output_format", "seed", "size"}),
    "google_native": frozenset({"count", "aspect_ratio", "image_size", "output_format"}),
    "openai_chat": frozenset({"aspect_ratio", "image_size"}),
}


class ImageGenReference(StrictBaseModel):
    """Референс для edit: file_id источника; ``page`` растризует страницу PDF."""

    model_config: ClassVar[ConfigDict] = ConfigDict(strict=True)

    file_id: str = Field(min_length=1)
    page: int | None = Field(default=None, ge=0)


class ImageModelOptions(StrictBaseModel):
    model: str | None = Field(
        default=None,
        min_length=1,
        json_schema_extra={"x-tool-setting": "image_model"},
        description="Модель изображения в формате provider:model. По умолчанию применяется настройка компании или платформы.",
    )


class ImagesGenerateArgs(ImageModelOptions):
    prompt: str = Field(
        ...,
        min_length=1,
        description="Текстовый промпт / инструкция редактирования.",
    )
    count: int = Field(
        default=1,
        ge=1,
        le=4,
        description="Число изображений 1..4.",
    )
    aspect_ratio: str | None = Field(
        default=None,
        description="Соотношение сторон 'W:H' (например '1:1', '3:2', '16:9'); null — по умолчанию модели.",
    )
    image_size: Literal["1K", "2K", "4K"] | None = Field(
        default=None,
        description="Размер выхода; null — по умолчанию модели.",
    )
    output_format: Literal["png", "jpeg", "webp"] | None = Field(
        default=None,
        description="Формат выходного файла; null — формат провайдера.",
    )
    include_bytes_b64: bool = Field(
        default=False,
        description="True — в files[] добавить bytes_b64 для превью в JSON tree.",
    )
    seed: int | None = Field(
        default=None,
        description="Seed генерации; unsupported_parameter, если модель не умеет.",
    )
    negative_prompt: str | None = Field(
        default=None,
        description="Негативный промпт; unsupported_parameter, если модель не умеет.",
    )


class ImagesEditArgs(ImagesGenerateArgs):
    references: list[ImageGenReference] = Field(
        ...,
        min_length=1,
        description=(
            "Референс-изображения: [{file_id}] или [{file_id, page}] — "
            "page (0-based) растризует страницу PDF в картинку до редактирования."
        ),
    )
    mask_file_id: str | None = Field(
        default=None,
        description="file_id маски; unsupported_parameter, если модель не умеет mask.",
    )


class ImageGenSpec(StrictBaseModel):
    """Канонический запрос image gen: prompt + references + параметры выхода."""

    model_config: ClassVar[ConfigDict] = ConfigDict(strict=True)

    prompt: str = Field(min_length=1)
    references: tuple[str, ...] = ()
    count: int = Field(default=1, ge=1, le=4)
    aspect_ratio: str | None = None
    image_size: Literal["1K", "2K", "4K"] | None = None
    output_format: Literal["png", "jpeg", "webp"] | None = None
    mask_file_id: str | None = None
    seed: int | None = None
    negative_prompt: str | None = None
    size: str | None = None
    transport: Literal["auto"] | ImageGenTransport = "auto"

    @model_validator(mode="after")
    def _check_references(self) -> ImageGenSpec:
        if any(ref.strip() == "" for ref in self.references):
            raise ValueError("references must be non-empty file_id strings")
        return self


class ImageGenResult(StrictBaseModel):
    """file_ids сохранённых изображений + сопроводительный текст, если вернули."""

    file_ids: list[str]
    text: str | None = None


class _ChatLLM(Protocol):
    async def chat(
        self,
        messages: list[Message],
        *,
        flow_turn: RouterTurn,
        extra_body: JsonObject | None = None,
    ) -> Message: ...


def _image_gen_requirements(*, editing: bool) -> AIRequestRequirements:
    return AIRequestRequirements(
        vision_required=editing,
        image_output_required=True,
    )


def _set_spec_parameters(spec: ImageGenSpec) -> list[str]:
    params: list[str] = []
    if spec.size is not None:
        params.append("size")
    if spec.count != 1:
        params.append("count")
    if spec.aspect_ratio is not None:
        params.append("aspect_ratio")
    if spec.image_size is not None:
        params.append("image_size")
    if spec.output_format is not None:
        params.append("output_format")
    if spec.mask_file_id is not None:
        params.append("mask_file_id")
    if spec.seed is not None:
        params.append("seed")
    if spec.negative_prompt is not None:
        params.append("negative_prompt")
    return params


def pick_image_gen_transport(
    resolved: ResolvedAIModel,
    spec: ImageGenSpec,
) -> ImageGenTransport:
    """Выбираем метод до отправки. Ошибка не запускает второй запрос."""
    if spec.transport != "auto":
        if spec.transport == "google_native" and resolved.provider != "google":
            raise ValueError(
                "image_gen: google_native transport requires a google model, "
                + f"resolved {resolved.provider}:{resolved.model}"
            )
        return spec.transport
    if resolved.provider == PROVIDER_OPENROUTER and resolved.capability == AICapability.IMAGE_GEN:
        return "images"
    if resolved.provider == "google":
        return "google_native"
    return "openai_chat"


def validate_image_gen_spec(spec: ImageGenSpec, transport: ImageGenTransport) -> None:
    """Set-параметры vs таблица поддержки транспорта; лимит references native."""
    if transport == "images" and spec.references:
        raise ValueError("images/generations requires a text-only prompt")
    if spec.size is not None and (spec.image_size is not None or spec.aspect_ratio is not None):
        raise ValueError("image_gen: size and image geometry are mutually exclusive")
    supported = _TRANSPORT_SUPPORTED_PARAMETERS[transport]
    unsupported = [p for p in _set_spec_parameters(spec) if p not in supported]
    if unsupported:
        raise ValueError(
            f"image_gen: unsupported_parameter:{unsupported[0]} "
            + f"(transport={transport}, unsupported={sorted(unsupported)})"
        )
    if transport == "google_native" and len(spec.references) > _IMAGE_GEN_MAX_REFERENCES:
        raise ValueError(
            f"image_gen: google_native supports at most {_IMAGE_GEN_MAX_REFERENCES} "
            + f"references, got {len(spec.references)}"
        )


def require_image_gen_enabled(image_gen: ImageGenConfig, *, usage: str) -> None:
    """Отклоняет вызов, если секция image gen выключена."""
    if usage == "":
        raise ValueError("usage is required.")
    if not image_gen.enabled:
        raise ValueError(f"{usage}: image_gen.enabled is required")


def _image_connection(resolved: ResolvedAIModel, provider: str) -> str:
    if resolved.cost_origin == "company":
        if not resolved.connection_id:
            raise ValueError("Images requires a bound company connection")
        return resolved.connection_id
    block = llm_provider_block(require_ai_platform().llm, provider)
    keys = collect_provider_api_keys(block) if block is not None else []
    if not keys or resolved.connection_id:
        raise ValueError("Images requires a managed Router connection")
    return router_connection_id(provider, keys[0])


class ImageGenClient:
    """Генерация (``generate``) и редактирование (``edit``) изображений.

    Результат — file_ids: native-путь сохраняет байты через FilesService
    (размещение определяет вызывающий сервис), chat-путь читает ``file_<hex>`` из ответа модели
    (persist делает LLM-рантайм).
    """

    def __init__(
        self,
        llm_runtime: LLMRuntime,
        image_gen: ImageGenConfig,
        *,
        model: str | None = None,
        output_spec: FileCreateSpec | None = None,
    ) -> None:
        if image_gen.timeout <= 0:
            raise ValueError("image_gen.timeout must be greater than 0.")
        self._llm_runtime: LLMRuntime = llm_runtime
        self._image_gen: ImageGenConfig = image_gen
        self._output_spec: FileCreateSpec | None = output_spec
        self._selection: AISelection | None = None
        if model is not None:
            provider, model_id = parse_image_gen_model(model)
            self._selection = AISelection(provider=provider, model=model_id)

    async def generate(
        self,
        spec: ImageGenSpec,
        *,
        turn: RouterTurn,
        resolved: ResolvedAIModel | None = None,
    ) -> ImageGenResult:
        if spec.references:
            raise ValueError("image_gen.generate: references require images.edit")
        if spec.mask_file_id is not None:
            raise ValueError("image_gen.generate: mask requires images.edit")
        return await self._run(
            spec, turn=turn,
            capability=AICapability.IMAGE_GEN,
            editing=False,
            resolved=resolved,
        )

    async def edit(
        self,
        spec: ImageGenSpec,
        *,
        turn: RouterTurn,
        resolved: ResolvedAIModel | None = None,
    ) -> ImageGenResult:
        if not spec.references:
            raise ValueError("image_gen.edit: references are required")
        return await self._run(
            spec, turn=turn,
            capability=AICapability.IMAGE_EDIT,
            editing=True,
            resolved=resolved,
        )

    def _resolve_model(self, capability: AICapability, *, editing: bool) -> ResolvedAIModel:
        resolved = resolve_ai_model(
            capability,
            selection=self._selection,
            requirements=_image_gen_requirements(editing=editing),
            include_platform_default=True,
        )
        if resolved is None:
            raise ValueError(
                f"ImageGenClient: platform default for capability={capability.value} is not configured"
            )
        return resolved

    async def _run(
        self,
        spec: ImageGenSpec,
        *,
        capability: AICapability,
        turn: RouterTurn,
        editing: bool,
        resolved: ResolvedAIModel | None,
    ) -> ImageGenResult:
        if resolved is None:
            resolved = self._resolve_model(capability, editing=editing)
        elif resolved.capability != capability:
            raise ValueError(
                "image_gen: resolved capability "
                + f"{resolved.capability.value} does not match {capability.value}"
            )
        transport = pick_image_gen_transport(resolved, spec)
        validate_image_gen_spec(spec, transport)
        logger.info(
            "image_gen.started",
            transport=transport,
            provider=resolved.provider,
            model=resolved.model,
            references=len(spec.references),
            count=spec.count,
        )
        if transport == "images":
            return await self._run_images(spec, resolved, turn)
        if transport == "google_native":
            return await self._run_google_native(spec, resolved, turn)
        return await self._run_openai_chat(spec, resolved, turn)

    async def _load_reference_bytes(
        self,
        reference_file_ids: tuple[str, ...], *, company_id: str,
    ) -> list[tuple[bytes, str]]:
        out: list[tuple[bytes, str]] = []
        for file_id in reference_file_ids:
            files = FileReader.require_files_service()
            file_record = await files.get_optional(file_id)
            if file_record is None or file_record.company_id != company_id:
                raise ValueError(f"ImageGenClient: reference file not found: {file_id}")
            file_bytes = await files.read_bytes(file_record, SystemPrincipal(company_id=company_id))
            if not file_bytes:
                raise ValueError(f"ImageGenClient: reference file empty: {file_id}")
            out.append((file_bytes, file_record.content_type))
        return out

    async def _run_images(self, spec: ImageGenSpec, resolved: ResolvedAIModel, turn: RouterTurn) -> ImageGenResult:
        model, provider = resolved.model, resolved.provider
        if not model or not provider or resolved.api_key:
            raise ValueError("Images requires a Router connection and a model")
        endpoint = resolved.base_url or resolve_provider_openai_v1_base_url(require_ai_platform().llm, provider)
        body: JsonObject = {"model": model, "prompt": spec.prompt, "n": spec.count, "response_format": "b64_json"}
        for name, value in (
            ("size", spec.size), ("resolution", spec.image_size), ("aspect_ratio", spec.aspect_ratio),
            ("output_format", spec.output_format), ("seed", spec.seed),
        ):
            if value is not None:
                body[name] = value
        encoded, headers = turn.authorize(
            body, method="images/generations", provider=provider, model=model, endpoint=endpoint,
            source="explicit", cost_origin=resolved.cost_origin, connection=_image_connection(resolved, provider), attempt=0,
        )
        async with httpx2.AsyncClient(trust_env=False, timeout=self._image_gen.timeout) as client:
            response = await client.post(f"{turn.url}/images/generations", headers=headers, content=encoded)
            _ = response.raise_for_status()
        images = _ImagesResponse.model_validate_json(response.content)
        if not images.data or len(images.data) > spec.count or (provider != PROVIDER_OPENROUTER and len(images.data) != spec.count):
            raise ValueError("Images returned an unexpected number of results")
        decoded = [_decode_image(item.b64_json) for item in images.data]
        files = [
            await self._persist_native_image(
                raw, content_type=mime, output_format=None, source_file_id="", provider=provider, model=model,
            )
            for raw, mime in decoded
        ]
        return ImageGenResult(file_ids=files)

    async def _run_openai_chat(
        self,
        spec: ImageGenSpec,
        resolved: ResolvedAIModel,
        turn: RouterTurn,
    ) -> ImageGenResult:
        parts: list[Part] = []
        if spec.references:
            logger.info("image_gen.references", count=len(spec.references))
            for file_bytes, content_type in await self._load_reference_bytes(spec.references, company_id=turn.company_id):
                parts.append(Part(raw=file_bytes, media_type=content_type))
        parts.append(Part(text=spec.prompt))

        extra_body: JsonObject = {"modalities": ["image", "text"]}
        image_config: JsonObject = {}
        if spec.aspect_ratio is not None:
            image_config["aspect_ratio"] = spec.aspect_ratio
        if spec.image_size is not None:
            image_config["image_size"] = spec.image_size
        if image_config:
            extra_body["image_config"] = image_config

        llm = self._image_llm(resolved)
        llm_response: Message = await llm.chat(
            [build_a2a_message(role=Role.ROLE_USER, parts=parts)],
            extra_body=extra_body, flow_turn=turn,
        )

        text = get_message_text(llm_response)
        file_ids = [f"file_{m.group(1)}" for m in _FILE_ID_RE.finditer(text)]
        if not file_ids:
            raise RuntimeError("ImageGenClient: LLM response contained no file_id")
        logger.info("image_gen.completed", file_ids=file_ids, count=len(file_ids))
        return ImageGenResult(file_ids=file_ids, text=text or None)

    def _image_llm(self, resolved: ResolvedAIModel) -> _ChatLLM:
        return self._llm_runtime.client_from_ai_model(resolved)

    async def _run_google_native(
        self, spec: ImageGenSpec, resolved: ResolvedAIModel, turn: RouterTurn,
    ) -> ImageGenResult:
        model = resolved.model
        google = require_ai_platform().llm.google
        endpoint = resolved.base_url if resolved.cost_origin == "company" else None
        if not endpoint and google is not None:
            endpoint = google.native_base_url
        if (not endpoint or not model or not re.fullmatch(r"[a-zA-Z0-9_.-]+", model) or model in {".", ".."}
                or resolved.provider != "google" or resolved.api_key or resolved.headers or resolved.folder_id
                or not turn.url.endswith("/v1")):
            raise ValueError("Google images require a Router connection and an exact model ID")
        connection = _image_connection(resolved, "google")
        parts: list[JsonObject] = [{"text": spec.prompt}]
        for data, mime in await self._load_reference_bytes(spec.references, company_id=turn.company_id):
            parts.append({"inlineData": {"mimeType": mime, "data": base64.b64encode(data).decode("ascii")}})
        image_config: JsonObject = {}
        if spec.aspect_ratio is not None:
            image_config["aspectRatio"] = spec.aspect_ratio
        if spec.image_size is not None:
            image_config["imageSize"] = spec.image_size
        config: JsonObject = {"responseModalities": ["TEXT", "IMAGE"]}
        if image_config:
            config["imageConfig"] = image_config
        body: JsonObject = {"contents": [{"role": "user", "parts": parts}], "generationConfig": config}
        url = f'{turn.url.removesuffix("/v1")}/v1beta/models/{model}:generateContent'
        file_ids: list[str] = []
        text: str | None = None
        async with httpx2.AsyncClient(trust_env=False, timeout=self._image_gen.timeout) as client:
            for index in range(spec.count):
                encoded, headers = turn.authorize(
                    body, method="generateContent", model=model, provider="google",
                    endpoint=endpoint.rstrip("/"), source="explicit", cost_origin=resolved.cost_origin,
                    connection=connection, attempt=0, image_index=index,
                )
                response = await client.post(url, headers=headers, content=encoded)
                _ = response.raise_for_status()
                result = _GenerateContentResponse.model_validate_json(response.content)
                raw, mime, caption = result.image()
                if caption:
                    text = caption
                file_ids.append(await self._persist_native_image(
                    raw, content_type=mime, output_format=spec.output_format, provider="google",
                    source_file_id=spec.references[0] if spec.references else "", model=model,
                ))
        return ImageGenResult(file_ids=file_ids, text=text)

    async def _persist_native_image(
        self,
        image_bytes: bytes,
        *,
        content_type: str,
        output_format: str | None,
        source_file_id: str,
        provider: str,
        model: str,
    ) -> str:
        out_bytes = image_bytes
        out_content_type = content_type
        if output_format is not None:
            out_bytes, out_content_type = _reencode_image(image_bytes, output_format)
        files_service = FileReader.require_files_service()
        suffix = {
            "image/png": "png",
            "image/jpeg": "jpg",
            "image/webp": "webp",
        }.get(out_content_type, "png")
        original_name = f"image-gen-edit.{suffix}" if source_file_id else f"image-gen.{suffix}"
        spec = self._output_spec or build_file_create_spec(
            source_kind=FileSourceKind.GENERATED_EPHEMERAL,
            source_ref=FileSourceRef(entity_id=source_file_id or None),
        )
        metadata: JsonObject = {**(spec.metadata or {}), "image_gen": True, "provider": provider, "model": model}
        if source_file_id:
            metadata["source_file_id"] = source_file_id
        spec = spec.model_copy(update={"metadata": metadata})
        created = await files_service.create(
            spec,
            out_bytes,
            original_name=original_name,
            content_type=out_content_type,
        )
        ref = stored_file_ref(created)
        if ref.file_id is None or not ref.file_id.strip():
            raise ValueError("ImageGenClient: persist returned empty file_id")
        return ref.file_id.strip()


def _decode_image(encoded: str) -> tuple[bytes, str]:
    raw = base64.b64decode(encoded, validate=True)
    with Image.open(BytesIO(raw), formats=("PNG", "JPEG", "WEBP")) as image:
        mime = _OUTPUT_FORMAT_CONTENT_TYPE[(image.format or "").lower()]
        image.verify()
    return raw, mime


class _GeneratedImage(BaseModel):
    b64_json: str = Field(min_length=1)


class _ImagesResponse(BaseModel):
    data: list[_GeneratedImage]


class _GenerateInlineData(BaseModel):
    data: str = Field(min_length=1)
    mimeType: Literal["image/png", "image/jpeg", "image/webp"]


class _GeneratePart(BaseModel):
    text: str | None = None
    thought: bool = False
    inlineData: _GenerateInlineData | None = None


class _GenerateCandidateContent(BaseModel):
    parts: list[_GeneratePart] = Field(default_factory=list)


class _GenerateCandidate(BaseModel):
    content: _GenerateCandidateContent | None = None


class _GenerateContentResponse(BaseModel):
    candidates: list[_GenerateCandidate] = Field(min_length=1, max_length=1)

    def image(self) -> tuple[bytes, str, str | None]:
        content = self.candidates[0].content
        parts = [part for part in content.parts if not part.thought] if content else []
        images = [part.inlineData for part in parts if part.inlineData is not None]
        if len(images) != 1:
            raise ValueError("Expected one final Gemini image")
        image = images[0]
        raw, mime = _decode_image(image.data)
        if mime != image.mimeType:
            raise ValueError("Gemini image content type mismatch")
        return raw, mime, "".join(part.text for part in parts if part.text) or None


def _reencode_image(raw: bytes, output_format: str) -> tuple[bytes, str]:
    """Перекодирование в требуемый output_format (native-путь)."""
    pil_format = {"png": "PNG", "jpeg": "JPEG", "webp": "WEBP"}[output_format]
    image = Image.open(BytesIO(raw))
    if output_format == "jpeg":
        image = image.convert("RGB")
    buffer = BytesIO()
    image.save(buffer, format=pil_format, quality=90)
    return buffer.getvalue(), _OUTPUT_FORMAT_CONTENT_TYPE[output_format]
