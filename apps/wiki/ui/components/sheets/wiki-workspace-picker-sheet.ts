import { WorkspacePickerSheet } from '@platform/lib/components/layout/workspace-picker-sheet.js';
import { registerBottomSheetKind } from '@platform/lib/utils/bottom-sheet-registry.js';

export class WikiWorkspacePickerSheet extends WorkspacePickerSheet {
    static bottomSheetKind = 'wiki.workspace_picker';
    static i18nNamespace = 'wiki';
    protected readonly workspaces = this.useResource('wiki/namespaces');
}

customElements.define('wiki-workspace-picker-sheet', WikiWorkspacePickerSheet);
registerBottomSheetKind(WikiWorkspacePickerSheet.bottomSheetKind, 'wiki-workspace-picker-sheet');
