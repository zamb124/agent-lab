"""DI процесса worktracker: ядро задач WorkItem."""

from typing import Annotated

from core.di import http_di, task_di
from core.di.platform import PlatformDi
from core.worktracker.di import work_queue_access
from core.worktracker.service import WorkItemService


class WorktrackerDi(PlatformDi, recipes=(work_queue_access,)):
    work_item_service: WorkItemService


Di = Annotated[WorktrackerDi, http_di(WorktrackerDi), task_di(WorktrackerDi)]
