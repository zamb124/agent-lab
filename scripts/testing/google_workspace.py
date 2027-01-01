"""One loopback Workspace endpoint map for the stack and in-process emulator."""

PORT = 18105


def emulator_routes(origin: str) -> dict[str, str]:
    return {
        "sheets_base": f"{origin}/v4",
        "docs_base": f"{origin}/v1/documents",
        "drive_base": f"{origin}/drive/v3",
        "drive_upload_base": f"{origin}/upload/drive/v3/files",
        "token_uri": f"{origin}/token",
    }
