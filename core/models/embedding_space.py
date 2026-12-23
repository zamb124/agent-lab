"""Идентификатор пространства векторов документов, общий для отбора, записи и запроса."""

import json
from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field


class EmbeddingSpace(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid")

    provider: str = Field(min_length=1)
    model: str = Field(min_length=1)
    dimension: int = Field(gt=0)
    mrl_output_dimension: int | None = Field(default=None, gt=0)

    @property
    def space_id(self) -> str:
        """Модель Inference имеет неизменяемую ревизию. Инструкция меняет только запрос."""
        return json.dumps(
            [self.provider, self.model, self.dimension, self.mrl_output_dimension], ensure_ascii=False,
        )
