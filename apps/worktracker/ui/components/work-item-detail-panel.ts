/**
 * WorkItemDetailPanel — боковая панель quick view (desktop).
 */

import { html, css } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import { navigateToWorkItemPage } from '@platform/lib/utils/work-item-deeplink.js';
import { renderTaskPanelHeader, taskPanelStyles } from '@platform/lib/components/work-item-notes.js';
import { WorktrackerUiEvents } from '../events/types.js';
import '@platform/lib/components/platform-icon.js';
import './work-item-detail-editor.js';

export class WorkItemDetailPanel extends PlatformElement {
    static i18nNamespace = 'worktracker';
    declare workItemId: string;
    declare panelOpen: boolean;
    private _routeSel: SelectController<unknown>;


    static override properties = {
        workItemId: { type: String, attribute: 'work-item-id' },
        panelOpen: { type: Boolean, reflect: true, attribute: 'panel-open' },
    };

    static override styles = [
        PlatformElement.styles,
        taskPanelStyles,
        css`
            :host {
                display: flex;
                flex-direction: column;
                min-height: 0;
                min-width: 0;
                container-type: inline-size;
                --task-inset: clamp(var(--space-4), 3vw, var(--space-10));
                background: var(--island-bg);
                border: 1px solid var(--island-border);
                box-shadow: var(--glass-shadow-medium);
                border-radius: var(--radius-xl);
                overflow: hidden;
            }
            :host(:not([panel-open])) { display: none; }
            :host(:focus-visible) { outline: 2px solid var(--accent); }
            .body {
                flex: 1;
                min-height: 0;
                overflow-y: auto;
                --title-size: clamp(var(--text-xl), 5cqi, var(--text-3xl));
                padding: var(--space-2) var(--task-inset) var(--space-6);
                display: flex;
                flex-direction: column;
            }
            work-item-detail-editor {
                flex: none;
                min-height: 0;
            }
        `,
    ];

    constructor() {
        super();
        this.workItemId = '';
        this.panelOpen = false;
        this._routeSel = this.select((state) => state.router.routeKey);
    }

    private _close() {
        this.dispatch(WorktrackerUiEvents.DETAIL_CLOSE, null);
    }

    private _openFullPage() {
        if (!this.workItemId) {
            return;
        }
        const routeKey = this._routeSel.value;
        const from = typeof routeKey === 'string' && routeKey.length > 0 && routeKey !== 'work_item_detail'
            ? routeKey
            : 'inbox';
        navigateToWorkItemPage(this.workItemId, this.bus, { from });
        this._close();
    }

    override render() {
        return html`
            ${renderTaskPanelHeader(this, () => this._openFullPage(), () => this._close())}
            <div class="body">
                <work-item-detail-editor
                    layout="panel"
                    work-item-id=${this.workItemId}
                    ?active=${this.panelOpen}
                ></work-item-detail-editor>
            </div>
        `;
    }
}

customElements.define('work-item-detail-panel', WorkItemDetailPanel);
