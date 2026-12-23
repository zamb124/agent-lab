"""Unit tests for scripts/gates/backend/platform_events gate honesty."""

from __future__ import annotations

from pathlib import Path

import scripts.gates.backend.platform_events as gate
from scripts.gates.kit import source_files


def test_local_command_reply_allows_succeeded_not_domain_updated() -> None:
    assert gate.LOCAL_COMMAND_REPLY_RE.search("networkle/entity_card/succeeded")
    assert gate.LOCAL_COMMAND_REPLY_RE.search("networkle/notes_list/loaded")
    assert gate.LOCAL_COMMAND_REPLY_RE.search("networkle/note/updated") is None
    assert gate.LOCAL_COMMAND_REPLY_RE.search("sync/call/accepted") is None


def test_ui_factory_resource_path() -> None:
    assert gate.is_ui_factory_resource_path(
        "apps/networkle/ui/events/resources/notes.resource.js"
    )
    assert gate.is_ui_factory_resource_path(
        "core/frontend/static/lib/events/resources/foo.resource.js"
    )
    assert not gate.is_ui_factory_resource_path("apps/networkle/ui/pages/note-page.js")
    assert not gate.is_ui_factory_resource_path("apps/sync/events.py")


def test_handler_reaches_reload_via_method_graph() -> None:
    text = """
    connectedCallback() {
        this.useEvent('networkle/note/updated', (event) => {
            this._onNotePush(event);
        });
    }
    _onNotePush(event) {
        this._reloadCardOnly();
    }
    _reloadCardOnly() {
        this._cardOp.run({ entity_id: 'x' });
    }
    """
    assert gate.check_push_handlers(text, "card.ts") == [
        "card.ts:3: useEvent(networkle/note/updated) → load/reload (merge in factory extraReducer)"
    ]


def test_handler_ui_flags_only_no_http() -> None:
    text = """
    connectedCallback() {
        this.useEvent('networkle/note/updated', e => this._patchFromPush(e.payload));
        this.useEvent(CoreEvents.AUTH_COMPANY_SWITCHED, () => this._cardOp.run());
    }
    _patchFromPush(payload) {
        this._markdownFormatting = false;
        this.requestUpdate();
    }
    """
    assert gate.check_push_handlers(text, "card.ts") == []


def test_collect_ui_factory_ignores_pages(tmp_path: Path) -> None:
    root = tmp_path
    page = root / "apps" / "networkle" / "ui" / "pages" / "note-page.js"
    page.parent.mkdir(parents=True)
    _ = page.write_text(
        "this.useEvent('networkle/note/updated', () => {});",
        encoding="utf-8",
    )
    resource = root / "apps" / "networkle" / "ui" / "events" / "resources" / "notes.resource.js"
    resource.parent.mkdir(parents=True)
    _ = resource.write_text(
        "case 'networkle/note/updated': return state;",
        encoding="utf-8",
    )
    files = [page, resource]
    consumed = gate.collect_ui_factory_consumed_types(files, root=root)
    assert "networkle/note/updated" in consumed
    # page path alone would not be enough if only page existed
    page_only = gate.collect_ui_factory_consumed_types([page], root=root)
    assert "networkle/note/updated" not in page_only


def test_flows_consumers_match_whole_event_constants(tmp_path: Path) -> None:
    worker, handler = (tmp_path / rel for rel in gate.FLOWS_DURABLE_CONSUMERS)
    for path in (worker, handler):
        path.parent.mkdir(parents=True, exist_ok=True)
    _ = worker.write_text("receive(ENTITY_CHANGED, NEXT_ITEM_REMOVED)")
    _ = handler.write_text("receive('sample/item/created', ITEM_REMOVED_LOCAL)")
    consts = {"ENTITY_CHANGED": "sample/item/updated", "ITEM_REMOVED": "sample/item/removed"}
    assert gate.collect_flows_durable_consumed_types(consts, root=tmp_path) == {
        "sample/item/updated", "sample/item/created",
    }


def test_event_gates_skip_generated_copies(tmp_path: Path) -> None:
    for directory in ("ui", "ui-dist", "embed-dist", "vendor", "node_modules"):
        path = tmp_path / "apps/flows" / directory / "index.js"
        path.parent.mkdir(parents=True)
        _ = path.write_text("export {}")
    files = source_files(("apps",), {".js"}, root=tmp_path, exclude=frozenset({"vendor"}))
    assert files == [tmp_path / "apps/flows/ui/index.js"]
