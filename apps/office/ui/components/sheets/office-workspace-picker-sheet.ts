import { WorkspacePickerSheet } from '@platform/lib/components/layout/workspace-picker-sheet.js';
import { registerBottomSheetKind } from '@platform/lib/utils/bottom-sheet-registry.js';

export class OfficeWorkspacePickerSheet extends WorkspacePickerSheet {
    static bottomSheetKind = 'office.workspace_picker';
    static i18nNamespace = 'documents';
    protected readonly workspaces = this.useResource('office/namespaces');
}

customElements.define('office-workspace-picker-sheet', OfficeWorkspacePickerSheet);
registerBottomSheetKind(OfficeWorkspacePickerSheet.bottomSheetKind, 'office-workspace-picker-sheet');
