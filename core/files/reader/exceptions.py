class FileReadError(Exception):
    """Ошибка распознавания или чтения файла через FileReader."""


class StoredFileNotFound(FileReadError):
    """The metadata or backing object is gone. Other read failures must propagate."""
