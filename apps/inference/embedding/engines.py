"""Инференс эмбеддера для Inference и ``apps.inference.openai_server_contracts``."""

from __future__ import annotations

import time
from typing import Literal, Protocol

import torch
from sentence_transformers import SentenceTransformer

from apps.inference.artifacts import model_snapshot
from apps.inference.catalog import ModelCatalog
from apps.inference.openai_server_contracts import (
    build_openai_embeddings_response,
    normalize_embedding_inputs,
    placeholder_embedding_vector,
)
from apps.inference.scheduler import check_cancelled
from apps.inference.shared import padded_batches, require_cuda_when_selected
from core.ai.retrieval_contracts import OpenAIEmbeddingsResponseBody
from core.config.models import InferenceInfraConfig
from core.imports import typed_view
from core.logging import get_logger
from core.websocket import WsCommandError

Backend = Literal["placeholder", "transformers"]

logger = get_logger(__name__)


class _Matrix(Protocol):
    shape: tuple[int, ...]

    def tolist(self) -> list[list[float]]: ...


class _Encoder(Protocol):
    max_seq_length: int | None
    default_prompt_name: str | None
    prompts: dict[str, str]

    def tokenizer(
        self, texts: list[str], *, truncation: bool, max_length: int, padding: bool,
    ) -> dict[str, list[list[int]]]: ...

    def encode(self, texts: list[str], *, normalize_embeddings: bool, batch_size: int) -> _Matrix: ...


class LocalEmbeddingEngine:
    """SentenceTransformer или placeholder; ответ совпадает с тем, что парсит ``AIEmbeddingClient``."""

    def __init__(self, cfg: InferenceInfraConfig, catalog: ModelCatalog) -> None:
        self._cfg: InferenceInfraConfig = cfg
        self._catalog: ModelCatalog = catalog
        self._backend: Backend = "placeholder"
        self._models: dict[str, SentenceTransformer] = {}
        self._device: str = "cpu"

    def setup(self, device: str | None) -> None:
        """Backend из конфига; ``placeholder`` не грузит веса — устройство не нужно."""
        self._backend = self._cfg.backend
        if self._backend == "placeholder":
            self._models = {}
            return
        if device:
            self._device = device

    def _ensure_model(self, hf_model_id: str, revision: str | None) -> SentenceTransformer:
        key = f"{hf_model_id}@{revision}"
        if key in self._models:
            return self._models[key]
        require_cuda_when_selected(self._device)
        use_bf16 = (
            self._cfg.embedding_use_bf16
            and self._device.startswith("cuda")
            and torch.cuda.is_bf16_supported()
        )
        model_kwargs: dict[str, str | bool] = {"low_cpu_mem_usage": True, "use_kernels": False}
        if use_bf16:
            model_kwargs["torch_dtype"] = "bfloat16"
        logger.info(
            "inference.loading.sentencetransformer.model.bf16",
            hf_model_id=hf_model_id,
            _device=self._device,
            bf16=use_bf16,
        )
        started_at = time.monotonic()
        model = SentenceTransformer(
            model_snapshot(hf_model_id, revision, offline=True),
            device=self._device,
            model_kwargs=model_kwargs, local_files_only=True, trust_remote_code=False,
        )
        logger.info("inference.model.loaded.s", hf_model_id=hf_model_id, value_1=time.monotonic() - started_at)
        self._models[key] = model
        return model

    def embed(self, requested_model: str, inp: str | list[str]) -> OpenAIEmbeddingsResponseBody:
        rid = requested_model.strip()
        entry = self._catalog.find_entry("embedding", rid)
        if entry is None:
            allowed = self._catalog.api_model_ids("embedding")
            logger.warning("inference.post.v1.embeddings.unknown_embedding_model.request", request=requested_model, allowed=allowed)
            raise WsCommandError(
                "unprocessable",
                f"Embedding: unknown model {requested_model!r}",
                error_code="ws_invalid_payload",
                error_params={
                    "reason": "unknown_embedding_model",
                    "model": requested_model,
                    "allowed": allowed,
                },
            )
        texts = normalize_embedding_inputs(inp)
        canonical = rid
        if not texts:
            raise ValueError("Empty embedding batch")

        max_n = 256
        if len(texts) > max_n:
            raise WsCommandError(
                "unprocessable",
                "Embedding: too many inputs",
                error_code="ws_invalid_payload",
                error_params={"reason": "too_many_inputs", "max": max_n, "got": len(texts)},
            )

        if self._backend == "placeholder":
            dimension = entry.dimension
            if dimension is None:
                raise ValueError("Placeholder embedding requires a model dimension")
            vectors = [
                placeholder_embedding_vector(text, dimension=dimension)
                for text in texts
            ]
            return build_openai_embeddings_response(model_id=canonical, vectors=vectors)

        model = self._ensure_model(entry.hf_model_id, entry.revision)
        started_at = time.monotonic()
        encoder = typed_view(model, SentenceTransformer, _Encoder)
        limit = min(self._cfg.max_length, entry.context_length or self._cfg.max_length,
                    encoder.max_seq_length or self._cfg.max_length)
        prompt = encoder.prompts[encoder.default_prompt_name] if encoder.default_prompt_name else ""
        # One extra token distinguishes an exact fit from silent truncation.
        ids = encoder.tokenizer(
            [prompt + text for text in texts], truncation=True, max_length=limit + 1, padding=False,
        )["input_ids"]
        if len(ids) != len(texts):
            raise ValueError("Embedding tokenizer count mismatch")
        vectors: list[list[float]] = [[] for _ in texts]
        for indices in padded_batches([len(row) for row in ids], self._cfg.model_batch_size, limit):
            check_cancelled()
            matrix = encoder.encode(
                [texts[i] for i in indices], normalize_embeddings=True, batch_size=len(indices),
            )
            if len(matrix.shape) != 2 or matrix.shape[0] != len(indices) or (entry.dimension and matrix.shape[1] != entry.dimension):
                raise TypeError("SentenceTransformer.encode must return a 2D embedding matrix")
            for i, vector in zip(indices, matrix.tolist(), strict=True):
                vectors[i] = vector
        logger.info(
            "inference.embedding.generated.model.texts.duration",
            canonical=canonical,
            texts=len(texts),
            duration=time.monotonic() - started_at,
        )
        return build_openai_embeddings_response(model_id=canonical, vectors=vectors)
