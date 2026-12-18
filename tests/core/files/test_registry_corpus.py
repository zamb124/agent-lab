"""Каждый формат реестра проходит через настоящий декодер на локальном файле."""

import pytest

from core.files.types import FILE_TYPE_REGISTRY, FileTypeEntry
from tests.core.files.corpus.decoders import check_decoder
from tests.core.files.corpus.manifest import local_examples

_EXAMPLES = local_examples()


@pytest.mark.asyncio
@pytest.mark.parametrize("entry", FILE_TYPE_REGISTRY, ids=lambda entry: entry.extension)
async def test_registered_format(entry: FileTypeEntry) -> None:
    assert entry.extension in _EXAMPLES, f"Нет локального образца {entry.extension}"
    await check_decoder(entry, _EXAMPLES[entry.extension])
