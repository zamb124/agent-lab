/**
 * platform-work-item-row — строка списка WorkItem (Linear-style).
 * Данные: prop `.item` (полный WorkItem) или lazy через work-item-id.
 */

import { platformAbsoluteUrl } from '../events/effects/embed-request-helpers.js';
import { changeStyles } from '../styles/shared/records.styles.js';
import { html, css, nothing } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, TemplateResult } from 'lit';
import { workItemLabels, isWorkItemState, workItemAssigneeUserId, type WorkItemLite } from '../utils/work-item-display.js';
import { workItemStateStyles } from '../styles/shared/work-item-state.styles.js';
import { PlatformElement } from '../platform-element/index.js';
import { buildWorkItemUrl, openWorkItemDetail, isMobileViewport, isWorktrackerAppPath } from '../utils/work-item-deeplink.js';
import { WorkItemLookup } from '../base/work-item-lookup.js';
import { surfaceActionStyles } from '../styles/shared/button.styles.js';
import { formatPlatformDate, formatPlatformDateTime, formatPlatformTime } from '../utils/format-platform-date.js';
import { isCalendarDay } from '../utils/instant.js';
import { renderEmptyCollection } from './platform-empty-state.js';
import './platform-user-chip.js';

export function focusWorkItemRow(root: ParentNode, id: string): void {
    for (const row of root.querySelectorAll<PlatformWorkItemRow>('platform-work-item-row')) {
        if ((row.item?.work_item_id ?? row.workItemId) !== id) continue;
        row.focus({ preventScroll: true });
        row.scrollIntoView({ block: 'nearest', inline: 'nearest' });
        return;
    }
}

export function renderEmptyWorkItems(
    host: PlatformElement,
    state: { readonly loading: boolean; readonly error: string | null },
    empty: string,
    onRetry: () => void,
) {
    return renderEmptyCollection(state, {
        icon: 'checklist', empty,
        loading: host.t('work_item.loading', null, 'platform'),
        failed: host.t('work_item.load_failed', null, 'platform'),
        retry: host.t('work_item.retry', null, 'platform'),
    }, onRetry);
}

export class PlatformWorkItemRow extends PlatformElement {
    static i18nNamespace = 'platform';

    static override properties: PropertyDeclarations = {
        displayLocale: { attribute: false },
        platformOrigin: { attribute: false },
        item: { attribute: false },
        workItemId: { type: String, attribute: 'work-item-id' },
        selected: { type: Boolean, reflect: true },
        changed: { type: Boolean },
    };
    declare displayLocale: string;
    declare platformOrigin: string;
    declare item: WorkItemLite | null;
    declare workItemId: string;
    declare selected: boolean;
    declare changed: boolean;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        workItemStateStyles,
        surfaceActionStyles,
        css`
            :host {
                display: block;
                min-width: 0;
            }
            :host(:not([snapshot])) { container: task-row / inline-size; }
            :host(:not(:first-child):not([selected])) .row {
                border-block-start-color: var(--task-row-divider, var(--border-subtle));
            }
            .row {
                display: flex;
                align-items: center;
                gap: var(--space-3);
                min-height: 64px;
                padding: var(--space-3);
                border-radius: var(--radius-md);
                border: 1px solid transparent;
                position: relative;
            }
            .side, ::slotted([slot="meta"]) { position: relative; }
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
            :host([selected]) .row {
                background: var(--accent-subtle);
                border-color: color-mix(in srgb, var(--accent) 40%, transparent);
            }
            .row .state-dot {
                align-self: flex-start;
                margin-top: var(--space-1);
                font-size: var(--text-base);
            }
            .main {
                flex: 1;
                min-width: 0;
                display: flex;
                flex-direction: column;
                gap: var(--space-1);
            }
            .title {
                margin: 0;
                font-size: var(--text-base);
                line-height: var(--leading-normal);
                font-weight: var(--font-medium);
                color: var(--text-primary);
                overflow-wrap: anywhere;
                text-wrap: pretty;
            }
            :host([selected]) .title { font-weight: var(--font-semibold); }
            .meta {
                display: flex;
                flex-wrap: wrap;
                align-items: center;
                gap: var(--space-2);
                font-size: var(--text-xs);
                color: var(--text-secondary);
            }
            .side {
                display: flex;
                align-items: center;
                gap: var(--space-2);
                flex: none;
                max-width: 35%;
                overflow-wrap: anywhere;
            }
            .side:has(> .meta) { pointer-events: none; }
            @container task-row (max-width: 22rem) {
                .row:has(.side) {
                    display: grid;
                    grid-template-columns: auto minmax(0, 1fr);
                    row-gap: var(--space-1);
                }
                .side { grid-column: 2; max-width: 100%; }
            }
            .loading {
                padding: var(--space-3) var(--space-4);
                color: var(--text-secondary);
                font-size: var(--text-sm);
            }
        `,
        changeStyles,
    ];

    constructor() {
        super();
        this.displayLocale = '';
        this.platformOrigin = '';
        this.item = null;
        this.workItemId = '';
        this.selected = false;
        this.changed = false;
    }

    private readonly locale = this.select(s => s.i18n.locale);
    private readonly lookup = new WorkItemLookup(this, () => this.item ? '' : this.workItemId);

    override focus(options?: FocusOptions): void {
        this.renderRoot.querySelector<HTMLButtonElement>('.row-action')?.focus(options);
    }

    _onOpen(): void {
        const item = this.item ?? this.lookup.value;
        const id = item
            ? item.work_item_id
            : (typeof this.workItemId === 'string' ? this.workItemId : '');
        if (!id) {
            throw new Error('platform-work-item-row: work_item_id required');
        }
        this.emit('work-item-open', {
            work_item_id: id,
            item,
            mobile: isMobileViewport(),
        });
        if (!this.hasAttribute('data-no-default-nav')) {
            if (isWorktrackerAppPath(location.pathname)) openWorkItemDetail(id, this.bus);
            else this.openLinkedObject({ kind: 'work_item', id });
        }
    }

    override render(): TemplateResult {
        const item = this.item ?? this.lookup.value;
        if (!item) {
            return html`<div class="loading">${this.t('work_item_badge.loading')}</div>`;
        }
        const locale = this.displayLocale || this.locale.value;
        const labels = workItemLabels(locale);
        const { state } = item;
        if (!isWorkItemState(state)) throw new Error('platform-work-item-row: invalid work item state');
        const status = labels.work_item_badge.state[state];
        const due = typeof item.due_date === 'string' && item.due_date.length >= 10
            ? this.hasAttribute('relative-day')
                ? isCalendarDay(item.due_date) ? '' : formatPlatformTime(item.due_date, locale)
                : formatPlatformDate(item.due_date, locale)
            : '';
        if (this.hasAttribute('snapshot') && item.work_item_id && item.created_at) {
            return html`<section class="snapshot">
                <h3 class="title">${item.title}</h3>
                <time class="meta" datetime=${item.created_at}>${formatPlatformDateTime(item.created_at, locale)}</time>
                <div class="status"><span class="state-dot" aria-hidden="true" data-state=${state}></span>${status}</div>
                <a href=${platformAbsoluteUrl(buildWorkItemUrl(item.work_item_id), this.platformOrigin)} target="_blank" rel="noopener noreferrer">${labels.work_item_preview.open}</a>
            </section>`;
        }
        const assignee = workItemAssigneeUserId(item);
        return html`
            <div class="row" ?data-remote-change=${this.changed}>
                <button class="row-action surface-action" type="button" aria-labelledby="title"
                    aria-describedby="meta" aria-current=${this.selected ? 'true' : nothing}
                    @click=${this._onOpen}></button>
                <span class="state-dot" aria-hidden="true" data-state=${state}></span>
                <div class="main">
                    <p id="title" class="title" title=${item.title}>${item.title}</p>
                    <div id="meta" class="meta">
                        <span>${status}</span>
                        <slot name="meta"></slot>
                        ${due ? html`<time datetime=${item.due_date}>· ${due}</time>` : ''}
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
