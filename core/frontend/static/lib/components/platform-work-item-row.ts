/**
 * platform-work-item-row — строка списка WorkItem (Linear-style).
 * Данные: prop `.item` (полный WorkItem) или lazy через work-item-id.
 */

import { html, css, nothing } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult } from 'lit';
import { workItemLabels, isWorkItemState, isLoadedWorkItem, workItemAssigneeUserId, type WorkItemLite } from '../utils/work-item-display.js';
import { PlatformElement } from '../platform-element/index.js';
import { buildWorkItemUrl, openWorkItemDetail, isMobileViewport } from '../utils/work-item-deeplink.js';
import type { OpController } from '../base/use-resource.js';
import { formatPlatformDate, formatPlatformDateTime } from '../utils/format-platform-date.js';
import './platform-icon.js';
import './platform-user-chip.js';

function _crmEntityId(item: WorkItemLite): string {
    if (!item || !Array.isArray(item.links)) {
        return '';
    }
    for (const link of item.links) {
        if (link && link.link_kind === 'crm_entity' && typeof link.entity_id === 'string') {
            return link.entity_id;
        }
    }
    return '';
}

export class PlatformWorkItemRow extends PlatformElement {
    static i18nNamespace = 'platform';

    static override properties: PropertyDeclarations = {
        displayLocale: { attribute: false },
        platformOrigin: { attribute: false },
        item: { attribute: false },
        workItemId: { type: String, attribute: 'work-item-id' },
        selected: { type: Boolean, reflect: true },
        showPreview: { type: Boolean, attribute: 'show-preview' },
        _loadedItem: { state: true },
    };
    declare displayLocale: string;
    declare platformOrigin: string;
    declare item: WorkItemLite | null;
    declare workItemId: string;
    declare selected: boolean;
    declare showPreview: boolean;
    declare _loadedItem: WorkItemLite | null;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                display: block;
                min-width: 0;
            }
            .row {
                display: flex;
                align-items: center;
                gap: var(--space-3);
                min-height: 60px;
                padding: var(--space-3) var(--space-4);
                border-radius: var(--radius-md);
                border: 1px solid transparent;
                cursor: pointer;
                transition: background 120ms ease, border-color 120ms ease;
            }
            .row:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; }
            :host([snapshot]) .title, :host([data-no-default-nav]) .title {
                white-space: normal;
                overflow-wrap: anywhere;
            }
            .snapshot {
                display: grid;
                gap: var(--space-2);
                padding: var(--space-4);
                border: 1px solid var(--border-subtle);
                border-radius: var(--radius-lg);
                background: var(--bg-surface);
            }
            .snapshot .title { font-size: var(--text-lg); font-weight: var(--font-semibold); }
            .snapshot .status { display: flex; align-items: center; gap: var(--space-2); font-weight: var(--font-semibold); }
            .snapshot a { color: var(--accent); font-size: var(--text-sm); justify-self: start; }
            .row:hover {
                background: var(--glass-tint-subtle);
            }
            :host([selected]) .row {
                background: var(--accent-subtle);
                border-color: color-mix(in srgb, var(--accent) 40%, transparent);
            }
            .state-dot {
                width: 10px;
                height: 10px;
                border-radius: 50%;
                flex-shrink: 0;
                background: var(--work-item-state-open);
            }
            .state-dot[data-state='in_progress'] { background: var(--work-item-state-in_progress); }
            .state-dot[data-state='blocked'] { background: var(--work-item-state-blocked); }
            .state-dot[data-state='done'] { background: var(--work-item-state-done); }
            .state-dot[data-state='cancelled'] { background: var(--work-item-state-cancelled); }
            .state-dot[data-state='failed'] { background: var(--work-item-state-failed); }
            .main {
                flex: 1;
                min-width: 0;
                display: flex;
                flex-direction: column;
                gap: 2px;
            }
            .title {
                margin: 0;
                font-size: var(--text-sm);
                font-weight: var(--font-medium);
                color: var(--text-primary);
                white-space: nowrap;
                overflow: hidden;
                text-overflow: ellipsis;
            }
            .meta {
                display: flex;
                flex-wrap: wrap;
                align-items: center;
                gap: var(--space-2);
                font-size: var(--text-xs);
                color: var(--text-tertiary);
            }
            .side {
                display: flex;
                align-items: center;
                gap: var(--space-2);
                flex-shrink: 0;
            }
            .loading {
                padding: var(--space-3) var(--space-4);
                color: var(--text-tertiary);
                font-size: var(--text-sm);
            }
        `,
    ];

    constructor() {
        super();
        this.displayLocale = '';
        this.platformOrigin = '';
        this.item = null;
        this.workItemId = '';
        this.selected = false;
        this.showPreview = false;
        this._loadedItem = null;
        this._getOp = null;
    }

    private _getOp: OpController | null;
    private readonly locale = this.select(s => s.i18n.locale);

    override updated(changed: PropertyValues<this>): void {
        super.updated(changed);
        if (
            (changed.has('workItemId') || changed.has('item'))
            && !this.item
            && typeof this.workItemId === 'string'
            && this.workItemId.length > 0
            && this._resolvedItem() === null
        ) {
            this._getOp ??= this.useOp('worktracker/work_item_get');
            void this._ensureLoaded();
        }
    }

    _resolvedItem(): WorkItemLite | null {
        if (isLoadedWorkItem(this.item)) {
            return this.item;
        }
        const mine = this._loadedItem;
        if (isLoadedWorkItem(mine) && mine.work_item_id === this.workItemId) {
            return mine;
        }
        const op = this._getOp;
        const result = op === null ? null : op.lastResult;
        if (isLoadedWorkItem(result) && result.work_item_id === this.workItemId) {
            return result;
        }
        return null;
    }

    // lastResult op'а общий для всех инстансов — результат кладём в
    // instance-поле, иначе список строк рендерит один и тот же item.
    async _ensureLoaded(): Promise<void> {
        const id = this.workItemId;
        const op = this._getOp;
        if (!id || !op) {
            return;
        }
        const result = await op.run({ work_item_id: id });
        if (isLoadedWorkItem(result) && result.work_item_id === id) {
            this._loadedItem = result;
        }
    }

    _onOpen(): void {
        const item = this._resolvedItem();
        const id = item
            ? item.work_item_id
            : (typeof this.workItemId === 'string' ? this.workItemId : '');
        if (!id) {
            throw new Error('platform-work-item-row: work_item_id required');
        }
        this.emit('work-item-open', {
            work_item_id: id,
            item,
            crm_entity_id: item ? _crmEntityId(item) : '',
            mobile: isMobileViewport(),
        });
        if (!this.hasAttribute('data-no-default-nav')) {
            openWorkItemDetail(id, this.bus);
        }
    }

    override render(): TemplateResult {
        const item = this._resolvedItem();
        if (!item) {
            return html`<div class="loading">${this.t('work_item_badge.loading')}</div>`;
        }
        const locale = this.displayLocale || this.locale.value;
        const labels = workItemLabels(locale);
        const { state } = item;
        if (!isWorkItemState(state)) throw new Error('platform-work-item-row: invalid work item state');
        const status = labels.work_item_badge.state[state];
        const due = typeof item.due_date === 'string' && item.due_date.length >= 10
            ? formatPlatformDate(item.due_date, locale)
            : '';
        if (this.hasAttribute('snapshot') && item.work_item_id && item.created_at) {
            return html`<section class="snapshot">
                <h3 class="title">${item.title}</h3>
                <time class="meta" datetime=${item.created_at}>${formatPlatformDateTime(item.created_at, locale)}</time>
                <div class="status"><span class="state-dot" data-state=${state}></span>${status}</div>
                <a href=${this.platformOrigin.replace(/\/$/, '') + buildWorkItemUrl(item.work_item_id)} target="_blank" rel="noopener noreferrer">${labels.work_item_preview.open}</a>
            </section>`;
        }
        const assignee = workItemAssigneeUserId(item);
        return html`
            <div class="row" role="button" tabindex="0"
                @click=${() => this._onOpen()}
                @keydown=${(e: KeyboardEvent) => {
                    if (e.key === 'Enter' || e.key === ' ') {
                        e.preventDefault();
                        this._onOpen();
                    }
                }}>
                <span class="state-dot" data-state=${state}></span>
                <div class="main">
                    <p class="title" title=${item.title}>${item.title}</p>
                    <div class="meta">
                        <span>${status}</span>
                        <slot name="meta"></slot>
                        ${due ? html`<span>· ${due}</span>` : ''}
                    </div>
                </div>
                ${this.hasAttribute('hide-assignee') ? nothing : html`<div class="side">
                    ${assignee
                        ? html`<platform-user-chip user-id=${assignee} size="sm"></platform-user-chip>`
                        : html`<span class="meta">${this.t('work_item.row_unassigned')}</span>`}
                </div>`}
            </div>
        `;
    }
}

customElements.define('platform-work-item-row', PlatformWorkItemRow);
