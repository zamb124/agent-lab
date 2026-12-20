"""DI процесса office: документы, каталоги и viewer."""

from typing import Annotated

from apps.office.services.callback_dedupe import OnlyOfficeCallbackDedupe
from apps.office.services.catalog_rag_index_service import OfficeCatalogRagIndexService
from apps.office.services.office_access_service import OfficeAccessService
from apps.office.services.onlyoffice_sessions import OnlyOfficeSessions
from apps.office.services.viewer_service import DocumentViewerService
from core.capabilities.document_operations import DocumentOperations
from core.clients.service_client import ServiceClient
from core.data_tables.service import DataTableService
from core.di import http_di, task_di
from core.di.platform import PlatformDi


class OfficeDi(PlatformDi):
    document_operations: DocumentOperations
    onlyoffice_sessions: OnlyOfficeSessions
    onlyoffice_callback_dedupe: OnlyOfficeCallbackDedupe
    catalog_rag_index_service: OfficeCatalogRagIndexService
    data_table_service: DataTableService
    office_access_service: OfficeAccessService
    service_client: ServiceClient
    viewer_service: DocumentViewerService


Di = Annotated[OfficeDi, http_di(OfficeDi), task_di(OfficeDi)]
