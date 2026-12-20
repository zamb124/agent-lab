"""Real Office files shared by the graph and guest SDK tests."""

import asyncio
import time
from io import BytesIO

from docx import Document
from httpx2 import AsyncClient
from openpyxl import Workbook


def docx_bytes(*paragraphs: str) -> bytes:
    doc = Document()
    for paragraph in paragraphs:
        doc.add_paragraph(paragraph)
    out = BytesIO()
    doc.save(out)
    return out.getvalue()


def docx_text(data: bytes) -> str:
    doc = Document(BytesIO(data))
    parts = [p.text for p in doc.paragraphs]
    for table in doc.tables:
        for row in table.rows:
            parts.extend((cell.text for cell in row.cells))
    return "\n".join(parts)


def xlsx_bytes() -> bytes:
    wb = Workbook()
    ws = wb.active
    if ws is None:
        raise RuntimeError("Workbook.active is required")
    ws.title = "Sheet1"
    ws["A1"] = "OLD_CELL"
    ws["B2"] = "keep"
    out = BytesIO()
    wb.save(out)
    return out.getvalue()


async def download_flow_file(flows_client_http: AsyncClient, headers: dict[str, str], file_id: str) -> bytes:
    deadline = time.monotonic() + 30.0
    last_status = 0
    last_body = ""
    while time.monotonic() < deadline:
        response = await flows_client_http.get(
            f"/frontend/api/v1/files/download/{file_id}", headers=headers
        )
        if response.status_code == 200:
            return response.content
        last_status = response.status_code
        last_body = response.text
        if response.status_code != 404:
            break
        await asyncio.sleep(0.2)
    raise AssertionError(
        f"download {file_id!r} failed: status={last_status}, body={last_body}"
    )
