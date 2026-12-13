/**
 * office-workspace-picker-sheet — bottom-sheet выбора рабочего пространства Документов
 * (mobile shell 2026).
 *
 * Заменяет на мобиле выпадающий список namespace из крышки `office-sidebar`. Контент —
 * список namespaces текущей компании, тап → setPlatformNamespaceSelection. На уровне
 * платформы tabs bottom-nav обращаются к этому sheet через `{ sheet: 'office.workspace_picker' }`.
 *
 * kind: 'office.workspace_picker'
 */

import { workspaceOption } from '@platform/lib/styles/shared/records.styles.js';
import { html, css } from 'lit';
import { PlatformBottomSheet } from '@platform/lib/components/layout/platform-bottom-sheet.js';
import { registerBottomSheetKind } from '@platform/lib/utils/bottom-sheet-registry.js';
import {
    getPlatformNamespaceSidebarSelection,
    setPlatformNamespaceSelection,
} from '@platform/lib/utils/platform-namespace.js';
import '@platform/lib/components/platform-icon.js';
import { renderLoadError } from '@platform/lib/components/platform-empty-state.js';
import type { CSSResultGroup, TemplateResult } from 'lit';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import type { ResourceController } from '@platform/lib/base/use-resource.js';
import type { AuthUser } from '@platform/lib/events/reducers/auth.js';

const FACTORY_NAME = 'office/namespaces';

export class OfficeWorkspacePickerSheet extends PlatformBottomSheet {
    static bottomSheetKind = 'office.workspace_picker';
    static i18nNamespace = 'documents';
    private _namespaces: ResourceController;
    private _authSel: SelectController<AuthUser | null>;
    private _namespaceSelectionByCompany: SelectController<Record<string, string>>;

    static override styles: CSSResultGroup = [
        PlatformBottomSheet.styles,
        css`
            .ws-list {
                display: flex;
                flex-direction: column;
                gap: var(--space-2);
            }

            .ws-item { ${workspaceOption} }

            .ws-item:hover {
                background: var(--glass-tint-medium);
                border-color: var(--glass-border-medium);
            }

            .ws-item:active {
                transform: scale(0.98);
            }

            .ws-item.active {
                background: var(--accent-subtle);
                border-color: var(--accent);
                color: var(--accent);
                font-weight: var(--font-semibold);
            }

            .ws-icon {
                color: var(--accent);
                display: inline-flex;
            }
        `,
    ];

    constructor() {
        super();
        this.snap = 'half';
        this._namespaces = this.useResource(FACTORY_NAME);
        this._authSel = this.select((s) => s.auth.user);
        this._namespaceSelectionByCompany = this.select(
            (s) => s.ui.namespace.selectionByCompany,
        );
    }

    override connectedCallback(): void {
        super.connectedCallback();
        this.heading = this.t('workspace_picker.title');
        this._namespaces.load(null);
    }

    private _currentSelection() {
        const user = this._authSel.value;
        const map = this._namespaceSelectionByCompany.value;
        if (!user || typeof user.company_id !== 'string') return null;
        const cid = user.company_id.trim();
        if (cid.length === 0) return null;
        if (Object.prototype.hasOwnProperty.call(map, cid)) {
            const entry = map[cid];
            if (entry === undefined || entry === 'all') return null;
            return entry;
        }
        const sidebar = getPlatformNamespaceSidebarSelection(cid);
        return sidebar === 'all' ? null : sidebar;
    }

    private _select(value: string) {
        const user = this._authSel.value;
        if (!user || typeof user.company_id !== 'string') {
            throw new Error('office-workspace-picker-sheet: cannot change namespace without active company_id');
        }
        setPlatformNamespaceSelection(user.company_id, value);
        this._requestClose();
    }

    override renderBody(): TemplateResult {
        const items = Array.isArray(this._namespaces.items) ? this._namespaces.items : [];
        if (items.length === 0) {
            if (this._namespaces.loading) return html`<platform-empty-state compact loading></platform-empty-state>`;
            if (this._namespaces.error) {
                return renderLoadError(this.t('workspace_picker.load_error'), this.t('workspace_picker.retry'),
                    () => this._namespaces.load(null));
            }
            return html`<platform-empty-state compact title=${this.t('sidebar.namespace_empty_placeholder')}></platform-empty-state>`;
        }
        const current = this._currentSelection();
        return html`
            <div class="ws-list">
                ${items.map((ns: Record<string, unknown>) => {
                    const name = typeof ns.name === 'string' ? ns.name : '';
                    const title = typeof ns.title === 'string' && ns.title.length > 0 ? ns.title : name;
                    const active = current === name;
                    return html`
                        <button
                            type="button"
                            class="ws-item ${active ? 'active' : ''}"
                            @click=${() => this._select(name)}
                        >
                            <span>${title}</span>
                            ${active
                                ? html`<span class="ws-icon"><platform-icon name="check" size="18"></platform-icon></span>`
                                : ''}
                        </button>
                    `;
                })}
            </div>
        `;
    }
}

customElements.define('office-workspace-picker-sheet', OfficeWorkspacePickerSheet);
registerBottomSheetKind(
    OfficeWorkspacePickerSheet.bottomSheetKind,
    'office-workspace-picker-sheet',
);
