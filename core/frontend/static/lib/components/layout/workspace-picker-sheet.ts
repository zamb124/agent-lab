import { html } from 'lit';
import type { ResourceController } from '../../base/use-resource.js';
import { selectWorkspaceName, setPlatformNamespaceSelection } from '../../utils/platform-namespace.js';
import { PlatformBottomSheet } from './platform-bottom-sheet.js';
import { workspaceOptions } from './platform-sidebar-namespace-select.js';

/** Services register only their factory and whether the company-wide view exists. */
export abstract class WorkspacePickerSheet extends PlatformBottomSheet {
    protected abstract readonly workspaces: ResourceController;
    protected get allLabel(): string { return ''; }
    private readonly company = this.select(s => s.auth.user?.company_id);
    private readonly selected = this.select(selectWorkspaceName);

    override connectedCallback() {
        super.connectedCallback();
        this.snap = 'half';
        this.heading = this.t('workspace_switcher.label', null, 'platform');
        if (!this.workspaces.loading && !this.workspaces.refreshing &&
            (this.workspaces.listTotal === null || this.workspaces.error)) this.workspaces.load();
    }

    override renderBody() {
        const id = this.company.value;
        if (!this.open || !id) return html``;
        return html`<platform-sidebar-namespace-select inline
            .label=${this.heading}
            .companyId=${id}
            .value=${this.selected.value}
            .options=${workspaceOptions(this.workspaces.items, id)}
            .allLabel=${this.allLabel}
            ?loading=${this.workspaces.loading}
            ?failed=${!!this.workspaces.error}
            @retry-request=${() => this.workspaces.load()}
            @dismiss-request=${() => this._requestClose()}
            @change=${(event: CustomEvent<{ value: string }>) => {
                if (this.company.value !== id) return;
                setPlatformNamespaceSelection(id, event.detail.value);
                this._requestClose();
            }}
        ></platform-sidebar-namespace-select>`;
    }
}
