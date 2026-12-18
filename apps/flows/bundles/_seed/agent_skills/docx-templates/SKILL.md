---
name: docx-templates
description: Fill Word (.docx) Jinja2 templates from state.files. Use after document-workspace when the user has a .docx template with placeholders.
allowed-tools: fill_docx_template
---

# DOCX templates

## Goal

Fill a `.docx` template (docxtpl / Jinja2) attached in `state.files` and return a new filled file.

## Procedure

1. Locate the Word template in `state.files`. If several templates are available, select the requested one by its original name.
2. Call `fill_docx_template` with `file_name`, `variables` and `output_original_name`. The result name must end with `.docx`. Use `strict=true` when every top-level placeholder must be supplied and extra fields should be rejected.
3. For a series, call the tool once per row. Pass a stable, non-sensitive `row_key` such as `batch-7/row-12`. Give different rows different keys even when the values match. Reuse the original key, template, filename, settings and variables on retry. A new template version produces a separate document.
4. Keep results in source order. Report failed rows separately and retry only those that need correction. If a successful row must change, assign a new revision key.
5. Return the saved files. Use `documents_open_file` for further editing.

## Notes

- Template must use Jinja2 markers (`{{ var }}`, `{% for %}`, filters).
- Empty `state.files` → ask the user to attach the template first.
