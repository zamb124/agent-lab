"""DI процесса sandbox."""

from collections.abc import AsyncIterator
from typing import Annotated

from apps.sandbox.config import SandboxSettings
from core.di import ServiceDi, http_di, recipe, task_di
from core.sandbox.supervisor import SandboxSupervisor


@recipe
async def supervisor(settings: SandboxSettings) -> AsyncIterator[SandboxSupervisor]:
    """Стартует дочерние granian и останавливает их при остановке процесса."""
    item = SandboxSupervisor(settings.sandbox)
    await item.start()
    yield item
    await item.aclose()


class SandboxDi(ServiceDi, recipes=(supervisor,)):
    supervisor: SandboxSupervisor


Di = Annotated[SandboxDi, http_di(SandboxDi), task_di(SandboxDi)]
