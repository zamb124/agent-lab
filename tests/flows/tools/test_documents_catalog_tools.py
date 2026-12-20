"""Registry contract for Documents catalog builtins (no IO)."""

from __future__ import annotations

from apps.flows.tools.builtin_catalog import builtin_tools
from apps.flows.tools.builtin_specs import builtin_tool_ids

_CATALOG_TOOL_IDS = (
    "documents_list_catalog",
    "documents_find",
    "documents_get_link",
)
_EXPECTED_TAGS = {"documents"}


def test_documents_catalog_builtins_registered_with_tags() -> None:
    registered = builtin_tool_ids()
    assert "read_file" in registered
    assert "documents_read" not in registered
    for tool_id in _CATALOG_TOOL_IDS:
        assert tool_id in registered
    for tool in (
        builtin_tools()["documents_list_catalog"],
        builtin_tools()["documents_find"],
        builtin_tools()["documents_get_link"],
    ):
        assert set(tool.tags) == _EXPECTED_TAGS
