"""Общий контракт баннера. Не зависит от транспорта, клиента и подключения к сервисам."""

from typing import Annotated

from pydantic import BaseModel, Field, TypeAdapter, ValidationError, model_validator

from core.utils.time import UTCInput

PushImageUrl = Annotated[
    str,
    Field(
        max_length=256,
        pattern=r"^https://linnex\.io/static/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-]+\.(?:png|jpg|jpeg)$",
    ),
]
_image = TypeAdapter(PushImageUrl)


def public_image(value: str | None) -> str | None:
    """Непроверенные метаданные не должны управлять загрузкой произвольного ресурса."""
    if value is None:
        return None
    try:
        return _image.validate_python(value)
    except ValidationError:
        return None


class PushPresentation(BaseModel, extra="forbid", frozen=True):
    """Данные для общедоступного баннера. Переход всегда берётся из action_url."""

    image_url: PushImageUrl | None = None
    countdown_until: UTCInput | None = None
    timer_id: str | None = Field(default=None, max_length=128, pattern=r"^[A-Za-z0-9_.:-]+$")
    timer_revision: UTCInput | None = None
    end_timer: bool = False

    @model_validator(mode="after")
    def validate_timer(self) -> "PushPresentation":
        if (self.timer_id is None) != (self.timer_revision is None):
            raise ValueError("A timer requires both an ID and its UTC revision")
        if self.end_timer:
            if not self.timer_id or self.countdown_until is not None:
                raise ValueError("Ending a timer requires its ID and no new deadline")
        elif self.timer_id and self.countdown_until is None:
            raise ValueError("A timer ID needs a deadline or an explicit end")
        return self
