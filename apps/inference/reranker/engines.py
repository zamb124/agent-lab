"""Инференс реранкера для Inference и ``apps.inference.openai_server_contracts``."""

from __future__ import annotations

from typing import Literal, Protocol, final

import torch
from transformers import AutoTokenizer, Qwen3Config, Qwen3ForCausalLM

from apps.inference.artifacts import model_snapshot
from apps.inference.catalog import ModelCatalog
from apps.inference.openai_server_contracts import (
    placeholder_rerank_scores,
)
from apps.inference.scheduler import check_cancelled
from apps.inference.shared import padded_batches, require_cuda_when_selected
from core.ai.retrieval_contracts import RerankResponseBody
from core.config.models import InferenceInfraConfig
from core.imports import typed_view
from core.logging import get_logger
from core.types import JsonObject
from core.websocket import WsCommandError

Backend = Literal["placeholder", "transformers"]

logger = get_logger(__name__)


class LocalRerankerEngine:
    """QwenReranker или placeholder; ответ ``{scores}`` как у ``AIRerankerHTTPClient``."""

    def __init__(self, cfg: InferenceInfraConfig, catalog: ModelCatalog) -> None:
        self._cfg: InferenceInfraConfig = cfg
        self._catalog: ModelCatalog = catalog
        self._backend: Backend = "placeholder"
        self._models: dict[str, QwenReranker] = {}
        self._device: str = "cpu"

    def setup(self, device: str | None) -> None:
        self._backend = self._cfg.backend
        if self._backend == "placeholder":
            self._models = {}
            return
        if not device:
            raise RuntimeError("Inference: empty device in setup()")
        self._device = device

    def rerank(self, query: str, passages: list[str], requested_model: str) -> RerankResponseBody:
        canonical_model = requested_model.strip()
        entry = self._catalog.find_entry("rerank", canonical_model)
        if entry is None:
            detail: JsonObject = {
                "reason": "unknown_rerank_model", "model": canonical_model, "allowed": self._catalog.api_model_ids("rerank"),
            }
            raise WsCommandError(
                "unprocessable",
                f"Rerank: unknown model {canonical_model!r}",
                error_code="ws_invalid_payload",
                error_params=detail,
            )
        if not passages:
            return RerankResponseBody(scores=[])
        if len(passages) > self._cfg.max_passages:
            raise WsCommandError(
                "unprocessable",
                "Rerank: too many passages",
                error_code="ws_invalid_payload",
                error_params={
                    "reason": "too_many_passages",
                    "max_passages": self._cfg.max_passages,
                    "got": len(passages),
                },
            )
        if len(query) > self._cfg.max_query_chars:
            raise WsCommandError(
                "unprocessable",
                "Rerank: query is too long",
                error_code="ws_invalid_payload",
                error_params={
                    "reason": "query_too_long",
                    "max_chars": self._cfg.max_query_chars,
                    "got": len(query),
                },
            )
        for i, p in enumerate(passages):
            if len(p) > self._cfg.max_passage_chars:
                raise WsCommandError(
                    "unprocessable",
                    "Rerank: passage is too long",
                    error_code="ws_invalid_payload",
                    error_params={
                        "reason": "passage_too_long",
                        "index": i,
                        "max_chars": self._cfg.max_passage_chars,
                        "got": len(p),
                    },
                )

        if self._backend == "placeholder":
            return RerankResponseBody(scores=placeholder_rerank_scores(query, passages))
        hf_model_id = entry.hf_model_id
        key = f"{hf_model_id}@{entry.revision}"
        if key not in self._models:
            require_cuda_when_selected(self._device)
            self._models[key] = QwenReranker(hf_model_id, entry.revision or "main", self._device, self._cfg)
        scores = self._models[key].score(query, passages, entry.context_length)
        if len(scores) != len(passages):
            raise WsCommandError(
                "unavailable",
                "Rerank scores length does not match passages",
                error_code="unavailable",
                error_params={
                    "reason": "scores_length_mismatch",
                    "expected": len(passages),
                    "got": len(scores),
                },
            )
        return RerankResponseBody(scores=scores)


class _Tokenizer(Protocol):
    def encode(self, text: str, *, add_special_tokens: bool) -> list[int]: ...
    def convert_tokens_to_ids(self, tokens: list[str]) -> list[int | None]: ...
    def __call__(
        self, texts: list[str], *, add_special_tokens: bool, truncation: bool, max_length: int,
    ) -> dict[str, list[list[int]]]: ...
    def pad(self, batch: dict[str, list[list[int]]], *, padding: bool, return_tensors: str) -> dict[str, torch.Tensor]: ...


class _TokenizerLoader(Protocol):
    def from_pretrained(
        self, source: str, *, local_files_only: bool, padding_side: str, trust_remote_code: bool,
    ) -> _Tokenizer: ...


class _Logits(Protocol):
    logits: torch.Tensor


class _Classifier(Protocol):
    config: Qwen3Config
    device: torch.device

    def eval(self) -> "_Classifier": ...
    def __call__(self, *, use_cache: bool, logits_to_keep: int, **inputs: torch.Tensor) -> _Logits: ...


class _ClassifierLoader(Protocol):
    def from_pretrained(
        self, source: str, *, local_files_only: bool, dtype: torch.dtype, device_map: str,
        use_safetensors: bool, use_kernels: bool,
    ) -> _Classifier: ...


@final
class QwenReranker:
    """Qwen3 relevance token posterior with bounded batches and one output position."""

    def __init__(self, source: str, revision: str, device: str, cfg: InferenceInfraConfig) -> None:
        directory = model_snapshot(source, revision, offline=True)
        self.tokenizer = typed_view(AutoTokenizer, type, _TokenizerLoader).from_pretrained(
            directory, local_files_only=True, padding_side="left", trust_remote_code=False,
        )
        dtype = torch.float32
        if device.startswith("cuda"):
            if cfg.use_bf16 and torch.cuda.is_bf16_supported():
                dtype = torch.bfloat16
            elif cfg.use_fp16:
                dtype = torch.float16
        self.model = typed_view(Qwen3ForCausalLM, type, _ClassifierLoader).from_pretrained(
            directory, local_files_only=True, dtype=dtype, device_map=device, use_safetensors=True, use_kernels=False,
        ).eval()
        if self.model.config.model_type != "qwen3":
            raise ValueError("Expected a Qwen3 reranker")
        self.batch_size = cfg.model_batch_size
        self.prefix = self.tokenizer.encode(
            '<|im_start|>system\nJudge whether the Document meets the requirements based on the Query '
            + 'and the Instruct provided. Note that the answer can only be "yes" or "no".'
            + '<|im_end|>\n<|im_start|>user\n', add_special_tokens=False,
        )
        self.suffix = self.tokenizer.encode(
            "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n", add_special_tokens=False,
        )
        self.limit = min(cfg.max_length, self.model.config.max_position_embeddings)
        no, yes = self.tokenizer.convert_tokens_to_ids(["no", "yes"])
        if self.limit <= len(self.prefix) + len(self.suffix) or no is None or yes is None or no == yes:
            raise ValueError("Incompatible Qwen3 profile")
        self.label_ids = [no, yes]

    @torch.inference_mode()
    def score(self, query: str, passages: list[str], context_length: int | None) -> list[float]:
        limit = min(self.limit, context_length or self.limit)
        content_limit = limit - len(self.prefix) - len(self.suffix)
        if content_limit <= 0:
            raise ValueError("Rerank prompt exceeds model context")
        scores = [0.0] * len(passages)
        prompt = (
            "<Instruct>: Given a web search query, retrieve relevant passages that answer the query"
            f"\n<Query>: {query}\n<Document>: "
        )
        texts = [prompt + passage for passage in passages]
        tokens = self.tokenizer(texts, add_special_tokens=False, truncation=True, max_length=content_limit + 1)
        rows = [self.prefix + ids + self.suffix for ids in tokens["input_ids"]]
        if len(rows) != len(passages):
            raise ValueError("Rerank tokenizer count mismatch")
        for indices in padded_batches([len(row) for row in rows], self.batch_size, limit):
            check_cancelled()
            batch = self.tokenizer.pad({"input_ids": [rows[i] for i in indices]}, padding=True, return_tensors="pt")
            inputs = {name: tensor.to(self.model.device) for name, tensor in batch.items()}
            logits = self.model(**inputs, use_cache=False, logits_to_keep=1).logits
            posterior = logits[:, -1, self.label_ids].float().softmax(dim=-1)[:, 1]
            if not torch.isfinite(posterior).all():
                raise ValueError("Invalid reranker output")
            for i, score in zip(indices, posterior.cpu(), strict=True):
                scores[i] = float(score)
        return scores
