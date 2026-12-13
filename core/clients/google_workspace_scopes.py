"""OAuth scopes registry for Google Workspace services used by Flows tools."""

from __future__ import annotations

from typing import Final

GOOGLE_OAUTH_SERVICE_CANONICAL: Final[str] = "workspace"

GOOGLE_SCOPE_DOCUMENTS: Final[str] = "https://www.googleapis.com/auth/documents"
GOOGLE_SCOPE_DRIVE_FILE: Final[str] = "https://www.googleapis.com/auth/drive.file"
GOOGLE_SCOPE_SPREADSHEETS: Final[str] = "https://www.googleapis.com/auth/spreadsheets"

GOOGLE_WORKSPACE_SCOPES: Final[tuple[str, ...]] = (
    GOOGLE_SCOPE_DOCUMENTS,
    GOOGLE_SCOPE_SPREADSHEETS,
    GOOGLE_SCOPE_DRIVE_FILE,
)
