"""Wire contracts shared by retrieval clients, Router probes and local execution."""

import math
from typing import ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field


class EmbeddingResponseItem(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="ignore", strict=True, allow_inf_nan=False)

    object: Literal["embedding"] = "embedding"
    index: int = Field(ge=0)
    embedding: list[float] = Field(min_length=1)


class EmbeddingResponsePayload(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="ignore")

    data: list[EmbeddingResponseItem] = Field(min_length=1)

    def ordered_vectors(self, expected_count: int) -> list[list[float]]:
        """Привязка к исходным текстам определяется индексом, а не порядком ответа."""
        if len(self.data) != expected_count:
            raise ValueError("Embedding response count does not match input count")
        items = sorted(self.data, key=lambda item: item.index)
        if any(item.index != position for position, item in enumerate(items)):
            raise ValueError("Embedding response indices do not match input positions")
        dimension = len(items[0].embedding)
        if any(len(item.embedding) != dimension for item in items):
            raise ValueError("Embedding response contains inconsistent dimensions")
        return [item.embedding for item in items]


class OpenAIEmbeddingsResponseBody(EmbeddingResponsePayload):
    """Local execution always reports the public name of the selected model."""

    object: Literal["list"] = "list"
    model: str
    usage: dict[str, int] | None = None

    def local_vectors(self, model: str, expected_count: int) -> list[list[float]]:
        vectors = self.ordered_vectors(expected_count)
        if self.model != model or any(not math.isclose(math.hypot(*v), 1, abs_tol=0.02) for v in vectors):
            raise ValueError("Invalid local embedding response")
        return vectors


class RerankResponseBody(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(strict=True, allow_inf_nan=False)

    scores: list[float] = Field(description="One score per passage in request order.")
