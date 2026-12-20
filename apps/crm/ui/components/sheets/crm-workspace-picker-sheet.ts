import { WorkspacePickerSheet } from '@platform/lib/components/layout/workspace-picker-sheet.js';
import { registerBottomSheetKind } from '@platform/lib/utils/bottom-sheet-registry.js';

export class CrmWorkspacePickerSheet extends WorkspacePickerSheet {
    static bottomSheetKind = 'crm.workspace_picker';
    static i18nNamespace = 'crm';
    protected readonly workspaces = this.useResource('crm/namespaces');
    protected override get allLabel() { return this.t('sidebar.all_namespaces'); }
}

customElements.define('crm-workspace-picker-sheet', CrmWorkspacePickerSheet);
registerBottomSheetKind(CrmWorkspacePickerSheet.bottomSheetKind, 'crm-workspace-picker-sheet');
