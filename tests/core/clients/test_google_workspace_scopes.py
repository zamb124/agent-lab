"""Единый набор запрашиваемых прав Workspace для инструментов FLOWS."""

from core.clients.google_workspace_scopes import (
    GOOGLE_OAUTH_SERVICE_CANONICAL,
    GOOGLE_WORKSPACE_SCOPES,
)


def test_workspace_requests_docs_sheets_and_drive_file():
    assert GOOGLE_OAUTH_SERVICE_CANONICAL == "workspace"
    assert GOOGLE_WORKSPACE_SCOPES == (
        "https://www.googleapis.com/auth/documents",
        "https://www.googleapis.com/auth/spreadsheets",
        "https://www.googleapis.com/auth/drive.file",
    )
