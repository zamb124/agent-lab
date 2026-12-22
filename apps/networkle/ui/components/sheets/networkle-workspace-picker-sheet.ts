import { WorkspacePickerSheet } from '@platform/lib/components/layout/workspace-picker-sheet.js';
import { registerBottomSheetKind } from '@platform/lib/utils/bottom-sheet-registry.js';

export class NetworkleWorkspacePickerSheet extends WorkspacePickerSheet {
    static bottomSheetKind = 'networkle.workspace_picker';
    static i18nNamespace = 'networkle';
    protected readonly workspaces = this.useResource('networkle/namespaces');
    protected override get allLabel() { return this.t('sidebar.all_namespaces'); }
}

customElements.define('networkle-workspace-picker-sheet', NetworkleWorkspacePickerSheet);
registerBottomSheetKind(NetworkleWorkspacePickerSheet.bottomSheetKind, 'networkle-workspace-picker-sheet');
