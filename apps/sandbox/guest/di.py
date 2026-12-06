"""DI workload guest: ферма code_agent."""

from typing import Annotated

from apps.sandbox.guest.services.farm_service import GuestFarmService
from core.clients.files_client import FilesClient
from core.clients.service_client import ServiceClient
from core.di import http_di, recipe, task_di
from core.di.platform import PlatformDi


@recipe
def files_client(service_client: ServiceClient) -> FilesClient:
    return FilesClient(service_client, service="office")


class SandboxGuestDi(PlatformDi, recipes=(files_client,)):
    farm_service: GuestFarmService


Di = Annotated[SandboxGuestDi, http_di(SandboxGuestDi), task_di(SandboxGuestDi)]
