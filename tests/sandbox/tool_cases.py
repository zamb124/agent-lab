"""Tool scenarios and JUnit evidence for guest and graph calls."""

from typing import Protocol

import pytest

from core.types import JsonObject

GRAPH_ONLY = frozenset({"sandbox_codegen", "load_agent_skill", "read_agent_skill_reference"})


class FunctionRequest(Protocol):
    @property
    def node(self) -> pytest.Item: ...


def observe(request: FunctionRequest, scope: str, tool: str, outcome: str) -> None:
    request.node.user_properties.append((f"sandbox.{scope}.{outcome}", tool))


_FILE = "sandbox.txt"
_EDITOR = {"flow_id": "form", "branch_id": "design"}
CLIENT_CALLS: dict[str, JsonObject] = {
    "local_read": {"path": _FILE},
    "local_write": {"path": _FILE, "content": "hello"},
    "local_edit": {"path": _FILE, "search_text": "hello", "replacement_text": "world"},
    "local_glob": {"pattern": "*.txt"},
    "local_grep": {"pattern": "hello"},
    "local_list_dir": {"path": "."},
    "local_shell": {"command": "pwd"},
    "local_mkdir": {"path": "sandbox"},
    "local_move": {"from": _FILE, "to": "sandbox/test.txt"},
    "local_delete": {"path": _FILE},
    "local_download_file": {"file_id": "sandbox", "path": _FILE},
    "local_upload_file": {"path": _FILE},
    "flows_editor_get_selection": {},
    "flows_editor_focus_node": {"node_id": "start"},
    "flows_editor_highlight_dataflow": {"node_id": "start"},
    "flows_editor_read_interface": {**_EDITOR, "page_id": None, "block_types": ["heading"]},
    "flows_editor_propose_interface": {
        **_EDITOR,
        "revision": "browser-revision",
        "changes_json": '[{"op":"edit_page","page_id":"main","page":{"page_id":"main","title":"Tools"}}]',
    },
}

_DOCUMENT = {"document_id": "sandbox-document"}
_SHEET = {"spreadsheet_id": "sandbox-sheet"}
_CELL: JsonObject = {"range": "Sheet1!A1", "values": [["sample"]]}
GOOGLE_CALLS: dict[str, JsonObject] = {
    "gdocs_create_document": {"title": "Sandbox"},
    "gdocs_read_document": {**_DOCUMENT},
    "gdocs_append_text": {**_DOCUMENT, "text": "example"},
    "gdocs_insert_text": {**_DOCUMENT, "text": "example", "index": 1},
    "gdocs_delete_range": {**_DOCUMENT, "start_index": 1, "end_index": 2},
    "gdocs_find_replace": {**_DOCUMENT, "find": "before", "replace": "after"},
    "gdocs_share_document": {**_DOCUMENT, "email": "test@example.invalid"},
    "sheets_create_spreadsheet": {"title": "Sandbox"},
    "sheets_list_sheets": {**_SHEET},
    "sheets_get_metadata": {**_SHEET},
    "sheets_add_sheet": {**_SHEET, "title": "Tab"},
    "sheets_rename_sheet": {**_SHEET, "sheet_id": 1, "title": "Tab"},
    "sheets_delete_sheet": {**_SHEET, "sheet_id": 1},
    "sheets_get_values": {**_SHEET, "range": "Sheet1!A1"},
    "sheets_clear_values": {**_SHEET, "range": "Sheet1!A1"},
    "sheets_append_rows": {**_SHEET, **_CELL},
    "sheets_update_values": {**_SHEET, **_CELL},
    "sheets_batch_get_values": {**_SHEET, "ranges": ["Sheet1!A1"]},
    "sheets_batch_clear_values": {**_SHEET, "ranges": ["Sheet1!A1"]},
    "sheets_batch_update_values": {**_SHEET, "data": [_CELL]},
    "sheets_share": {**_SHEET, "email": "test@example.invalid"},
}

# Every operation names an absent binding. Authorization must finish before any mail transport.
MAIL_CALLS: dict[str, JsonObject] = {
    "mail_list_folders": {},
    "mail_list_messages": {},
    "mail_list_members": {},
    "mail_add_member": {"user_id": "sandbox-member"},
    "mail_remove_member": {"user_id": "sandbox-member"},
    "mail_set_default_binding": {},
    "mail_healthcheck_binding": {},
    "mail_patch_binding": {"sync_enabled": False},
    "mail_search_messages": {"q": "Sandbox"},
    "mail_get_message": {"uid": "1"},
    "mail_get_thread": {"uid": "1"},
    "mail_set_flags": {"uid": "1", "seen": True},
    "mail_move_message": {"uid": "1", "destination_folder": "Archive"},
    "mail_save_draft": {"subject": "Sandbox", "body_text": "Draft"},
    "mail_sync_now": {},
    "mail_send": {"subject": "Sandbox", "body_text": "Test", "to_addresses": ["test@example.invalid"]},
}
