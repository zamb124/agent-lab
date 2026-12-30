"""Единая регистрация порта доступа к очередям для потребителей Worktracker."""

from core.authz.service import AuthzService
from core.di import recipe
from core.worktracker.access_service import WorkQueueAccessService
from core.worktracker.queue_access import WorkQueueAccessPort


@recipe
def work_queue_access(authz_service: AuthzService) -> WorkQueueAccessPort:
    return WorkQueueAccessService(authz_service)
