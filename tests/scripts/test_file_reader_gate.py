"""File content uses the shared reader independently of the calling service."""

import pytest

from scripts.gates.files.file_reader import violations_in


@pytest.mark.parametrize(
    "source",
    [
        "import fitz as parser",
        "from pypdf import PdfReader",
        "from core.files.reader.service import FileDecoder as Reader",
        "reader.read_raw_bytes(data)",
        "read_raw(data)",
        "tool = 'documents_read'",
        "call('documents.read')",
    ],
)
def test_reader_bypass_is_rejected(source: str) -> None:
    assert violations_in(source, "apps/example/parse.py")


def test_format_exceptions_are_local_to_native_adapter() -> None:
    editor = "apps/office/services/document_mutations.py"
    assert not violations_in("from docx import Document", editor)
    assert violations_in("import fitz", editor)
    assert violations_in("import docx", "apps/office/services/summarize.py")
    assert not violations_in("await FileReader().read(ref, args)", "apps/example/parse.py")
