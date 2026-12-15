from __future__ import annotations

from io import BytesIO

import pytest
from docx import Document
from openpyxl import Workbook, load_workbook

from apps.office.services.document_mutations import (
    DocumentMutationError,
    append_text_to_document,
    replace_text_in_document,
    update_spreadsheet_cells,
)


def _docx_bytes(*paragraphs: str) -> bytes:
    doc = Document()
    for text in paragraphs:
        doc.add_paragraph(text)
    out = BytesIO()
    doc.save(out)
    return out.getvalue()


def _xlsx_bytes() -> bytes:
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Data"
    ws["A1"] = "hello old"
    ws["B2"] = 10
    out = BytesIO()
    wb.save(out)
    return out.getvalue()


def test_replace_text_in_txt_case_insensitive():
    data, count = replace_text_in_document(
        data=b"Hello old\nhello OLD\n",
        original_name="notes.txt",
        find="old",
        replace="new",
        match_case=False,
    )

    assert data == b"Hello new\nhello new\n"
    assert count == 2


def test_replace_and_append_docx_roundtrip():
    data, count = replace_text_in_document(
        data=_docx_bytes("Project status: old"),
        original_name="report.docx",
        find="old",
        replace="ready",
        match_case=True,
    )
    appended = append_text_to_document(
        data=data,
        original_name="report.docx",
        text="Next line",
    )
    doc = Document(BytesIO(appended))

    assert count == 1
    assert [p.text for p in doc.paragraphs] == ["Project status: ready", "Next line"]


def test_replace_and_update_xlsx_roundtrip():
    data, count = replace_text_in_document(
        data=_xlsx_bytes(),
        original_name="data.xlsx",
        find="old",
        replace="new",
        match_case=True,
    )
    updated = update_spreadsheet_cells(
        data=data,
        original_name="data.xlsx",
        sheet="Data",
        cells={"B2": 20, "C3": "done"},
    )
    wb = load_workbook(BytesIO(updated))
    ws = wb["Data"]

    assert count == 1
    a1_value = ws["A1"].value
    b2_value = ws["B2"].value
    assert a1_value == "hello new"
    assert b2_value == 20
    c3_value = ws["C3"].value
    assert isinstance(c3_value, str)
    assert c3_value == "done"


def test_update_csv_expands_rows_and_columns():
    data = update_spreadsheet_cells(
        data=b"a,b\n",
        original_name="data.csv",
        sheet=None,
        cells={"C2": "x", "A3": 5},
    )

    assert data.decode("utf-8").splitlines() == ["a,b", ",,x", "5"]


def test_unsupported_extension_is_rejected():
    with pytest.raises(DocumentMutationError):
        _ = append_text_to_document(data=b"abc", original_name="archive.zip", text="x")


def test_reject_word_review_layers_before_rewriting() -> None:
    from zipfile import ZipFile

    doc = Document()
    para = doc.add_paragraph("Payment 7 days")
    _ = doc.add_comment(para.runs[0], text="Check this date", author="Reviewer")
    doc.add_table(rows=1, cols=1).cell(0, 0).text = "Value"
    original = BytesIO()
    doc.save(original)
    revised = BytesIO()
    with ZipFile(original) as source, ZipFile(revised, "w") as output:
        for name in source.namelist():
            content = source.read(name)
            if name == "word/document.xml":
                content = content.replace(
                    b"<w:body>",
                    b'<w:body><w:p><w:ins w:id="2" w:author="Editor"><w:r><w:t>Revision</w:t></w:r></w:ins></w:p>',
                )
            output.writestr(name, content)
    with pytest.raises(DocumentMutationError, match="tracked changes"):
        _ = replace_text_in_document(
            data=revised.getvalue(),
            original_name="terms.docx",
            find="7",
            replace="9",
            match_case=True,
        )
    unchanged = Document(BytesIO(revised.getvalue()))
    assert unchanged.tables[0].cell(0, 0).text == "Value"
    assert len(unchanged.comments) == 1 and "7 days" in unchanged.paragraphs[-1].text


def test_xlsx_update_and_replace_preserve_formulas_other_sheets_and_types() -> None:
    wb = Workbook()
    ws = wb.worksheets[0]
    ws.title = "Terms"
    ws["A1"] = 7
    ws["A2"] = "Terms"
    ws["A3"] = True
    totals = wb.create_sheet("Totals")
    totals["A1"] = "=Terms!A1*5"
    wb.calculation.fullCalcOnLoad = False
    buffer = BytesIO()
    wb.save(buffer)
    edited = update_spreadsheet_cells(
        data=buffer.getvalue(), original_name="report.xlsx", sheet="Terms", cells={"A1": 9}
    )
    reloaded = load_workbook(BytesIO(edited))
    assert reloaded.calculation.fullCalcOnLoad
    assert reloaded["Terms"]["A1"].value == 9
    assert reloaded["Terms"]["A3"].value is True
    assert reloaded["Totals"]["A1"].value == "=Terms!A1*5"
    text, count = replace_text_in_document(
        data=edited, original_name="report.xlsx", find="Terms", replace="Contract", match_case=True
    )
    assert count == 1
    saved = load_workbook(BytesIO(text))
    assert saved["Terms"]["A2"].value == "Contract"
    assert saved["Totals"]["A1"].value == "=Terms!A1*5"
