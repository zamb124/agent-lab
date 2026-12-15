"""Regression tests for page boundaries, versions and metadata-only reads."""
from io import BytesIO

import pytest
from docx import Document
from reportlab.pdfgen.canvas import Canvas

from core.files.reader import FileReader, ReadFileArgs
from core.files.file_ref import FileRef
from core.files.reader.engine import read_files_to_envelope
from core.files.reader.extract_cache import extract_cache_key
from core.files.reader.models import FileSelection
from core.files.reader.render import render_file_result

@pytest.mark.parametrize("ext",["txt","docx"])
async def test_resume_inside_page_restores_both_complete_versions(ext:str,unique_id:str) -> None:
    reader = FileReader()
    for days in [10,90]:
        lines = [f"{i}. Стороны обязуются соблюдать порядок уведомления о доставке товара по договору." for i in range(1,1801)]
        lines[599] = f"600. Срок уведомления о доставке товара по договору составляет {days} дней."
        lines.append(f"Приложение. Оплата в течение {days} дней после приёмки.")
        if ext == "txt":
            raw="\n".join(lines).encode()
        else:
            doc=Document()
            for line in lines:
                doc.add_paragraph(line)
            out=BytesIO()
            doc.save(out)
            raw=out.getvalue()
        extract=await reader.read(raw, ReadFileArgs(),file_id=unique_id,file_name=f"test.{ext}")
        full=await render_file_result(extract,ReadFileArgs(),tool_name="read_file",budget=1_000_000)
        expected="".join(r.result for r in full.results)
        assert f"составляет {days} дней" in expected
        assert f"в течение {days} дней" in expected
        restored=[]
        args=ReadFileArgs()
        for budget in [1,7,9,49999,50000,50000,50000]:
            window=await render_file_result(extract,args,tool_name="read_file",budget=budget)
            assert sum(r.span_chars for r in window.results)<=budget
            restored.extend(r.result for r in window.results)
            if window.complete:
                break
            c=window.continuation
            assert c.has_more
            assert (c.next_page_start,c.next_offset)>(args.page_start,args.page_offset)
            args=ReadFileArgs(page_start=c.next_page_start,page_offset=c.next_offset)
        assert window.complete
        assert "".join(restored)==expected

def test_cache_is_bound_to_content_version() -> None:
    assert extract_cache_key(file_id="a",checksum="v1")!=extract_cache_key(file_id="a",checksum="v2")
    assert extract_cache_key(file_id="a",checksum=None) is None

async def test_pdf_overview_and_zero_budget(tmp_path) -> None:
    path=tmp_path/"policy.pdf"
    doc=Canvas(str(path))
    for i in range(248):
        doc.drawString(10,100,f"Secret header page {i+1}")
        doc.showPage()
    doc.save()
    ref=FileRef(original_name=path.name,url=str(path),file_size=path.stat().st_size,content_type="application/pdf")
    for budget in [0,17,600]:
        env=await read_files_to_envelope([ref],ReadFileArgs(budget=budget,mode="overview"),tool_name="read_file")
        f=env.files[0]
        assert f.success and f.complete and not f.pages_read
        assert f.page_layout.pages_total==248
        assert env.result_chars_returned<=budget
        assert "Secret" not in env.model_dump_json()
    content=await read_files_to_envelope([ref],ReadFileArgs(page_start=41,page_end=44),tool_name="read_file")
    assert content.files[0].pages_read==[41,42,43,44]
    assert "42" in content.files[0].results[0].result

def test_selection_conflicts() -> None:
    with pytest.raises(ValueError,match="page_end"):
        FileSelection(file_id="doc",page_start=4,page_end=2)
    with pytest.raises(ValueError,match="cursors"):
        ReadFileArgs(cursors=["opaque"],page_start=1)
