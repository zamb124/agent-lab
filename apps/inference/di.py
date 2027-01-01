"""A single runtime is shared by lifecycle and request scopes."""

from typing import Annotated

from apps.inference.config import InferenceServiceSettings
from apps.inference.runtime import Runtime
from core.di import ServiceDi, http_di, recipe, task_di


@recipe
def runtime(settings: InferenceServiceSettings) -> Runtime:
    return Runtime(
        settings.inference.infra, replica_token=settings.router_inference_token,
        permit_public_key=settings.router_permit_public_key, warmup_key=settings.router_warmup_private_key,
    )


class InferenceDi(ServiceDi, recipes=(runtime,)):
    runtime: Runtime


Di = Annotated[InferenceDi, http_di(InferenceDi), task_di(InferenceDi)]
