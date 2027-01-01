"""Inputs shared by the Flows API and platform capabilities."""

from operator import is_none
from typing import Annotated
from uuid import UUID

from pydantic import Field

from core.models.base import StrictBaseModel


class _Instructions(StrictBaseModel):
    instructions: str = Field(
        min_length=1, max_length=8000,
        description="Complete role instructions. The first 240 characters are visible in the catalog.",
    )


class AssistantRole(_Instructions):
    name: str = Field(min_length=1, max_length=100, description="Name shown in the company catalog.")

    def identity(self) -> str:
        return f"Ты {self.name}.\n{self.instructions}"

    def description(self) -> str:
        return self.instructions[:240]


class AssistantVersion(StrictBaseModel):
    flow_id: str = Field(
        pattern=r"^agent_[0-9a-f]{32}$", description="ID returned after flows.create_assistant approval."
    )
    version: str = Field(
        min_length=1, max_length=128, description="Current version from flows.inspect. Stale versions fail."
    )


ASSISTANT_LIMIT = 12


type PublicationId = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]


class AssistantBinding(AssistantVersion):
    publication_id: PublicationId | None = Field(
        default=None, exclude_if=is_none, description="Publication ID from the selected assistant binding, when present.",
    )


class AssistantAudience(AssistantBinding):
    group_name: str | None = Field(default=None, min_length=1, max_length=128, exclude_if=is_none)


class AssistantChoice(AssistantAudience):
    name: str


class AssistantChoices(StrictBaseModel):
    items: list[AssistantChoice]
    next_offset: int | None
    groups: list[str] | None = Field(default=None, exclude_if=is_none)


class AssistantRevision(AssistantVersion, _Instructions):
    """Change the instructions on one version of a template assistant."""


class AssistantRevisionRequest(AssistantRevision):
    preview: bool


class AssistantRevisionResult(StrictBaseModel):
    name: str
    version: str
    previous_instructions: str


TRIAL_MAX_TOKENS = 1024
TRIAL_TIMEOUT_SECONDS = 60


class AssistantMessage(StrictBaseModel):
    message: str = Field(min_length=1, max_length=4000, description="One message for the assistant.")


class AssistantTrial(AssistantMessage, AssistantBinding):
    """Test the published role with one text input, without tools or company memory. After approval use action.status to check result.state and read result.response on completion."""


class AssistantTrialRequest(AssistantTrial):
    request_id: UUID | None = Field(default=None, description="Omit to preview without starting a task.")


class AssistantTrialPreview(StrictBaseModel):
    name: str
    instructions: str


class AssistantTask(AssistantVersion):
    task_id: str
    context_id: str
