"""Зависимости чтения документов для HTTP-сервисов и воркеров."""

from core.files.reader import FileReader
from core.files.service import FilesService
from core.text_transforms import TextTransformService


async def configure_file_reader(
    files_service: FilesService,
    text_transform_service: TextTransformService,
) -> None:
    FileReader.configure_asset_persist(files_service)
    FileReader.configure_text_transform(text_transform_service)
