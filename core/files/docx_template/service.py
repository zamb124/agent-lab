"""
DocxTemplater — одна ссылка на файл (FileRef): dict из state.files или FileRecord.

- ``await fill(file_ref, context, *, strict=..., date_iso=...)`` → bytes;
- ``await fill_and_create(..., strict=..., date_iso=..., public=...)`` → FileRecord.
"""

from __future__ import annotations

import asyncio
from functools import partial

from core.files.docx_template.engine import render_docx_template_bytes
from core.files.docx_template.files_ref import read_template_bytes_from_file_ref
from core.files.file_ref import FileRef
from core.files.models import FileRecord
from core.files.service import GeneratedContent
from core.files.writer import FileWriteError, FileWriter
from core.types import DocxTemplateContext


class DocxTemplater:
    """
    Заполнение .docx с плейсхолдерами Jinja2 (docxtpl).

    Источник шаблона — FileRef: `url` или `file_id` в хранилище (как у FileReader).
    """

    async def fill(
        self,
        file_ref: FileRef,
        context: DocxTemplateContext,
        *,
        strict: bool = False,
        date_iso: bool = True,
    ) -> bytes:
        template_bytes = await read_template_bytes_from_file_ref(file_ref)
        return await asyncio.to_thread(
            render_docx_template_bytes, template_bytes,
            context,
            strict=strict,
            date_iso=date_iso,
        )

    async def fill_and_create(
        self,
        *,
        file_ref: FileRef,
        context: DocxTemplateContext,
        output_original_name: str,
        strict: bool = False,
        date_iso: bool = True,
        public: bool = False,
        writer: FileWriter | None = None,
        input_digest: str | None = None,
    ) -> FileRecord:
        name = (output_original_name or "").strip()
        if not name.lower().endswith(".docx"):
            raise FileWriteError("output_original_name must end with .docx")

        render = partial(self.fill, file_ref, context, strict=strict, date_iso=date_iso)
        rendered = GeneratedContent(input_digest, render) if input_digest is not None else await render()
        fw = writer if writer is not None else FileWriter()
        return await fw.write(
            content=rendered,
            original_name=name,
            content_mode="raw",
            public=public,
        )


__all__ = ["DocxTemplater"]
