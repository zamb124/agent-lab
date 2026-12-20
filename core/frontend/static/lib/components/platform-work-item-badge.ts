/**
 * platform-work-item-badge — cross-service chip/row/card для WorkItem.
 *
 * Источник данных: prop `.item` (zero HTTP) или lazy GET через `worktracker/work_item_get`.
 * Hover preview — `<platform-work-item-preview>` (если `show-preview`).
 */

import { html, css, nothing } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult } from 'lit';
import { PlatformElement } from '../platform-element/index.js';
import { WorkItemLookup } from '../base/work-item-lookup.js';
import { surfaceActionStyles } from '../styles/shared/button.styles.js';
import type { SelectController } from '../events/select-controller.js';
import { openWorkItemDetail } from '../utils/work-item-deeplink.js';
import { isIsoDateLike, isWorkItemState, workItemAssigneeUserId, type WorkItemLite } from '../utils/work-item-display.js';
import { formatPlatformDate } from '../utils/format-platform-date.js';
import './platform-icon.js';
import './platform-user-chip.js';
import './platform-work-item-preview.js';

const ALLOWED_SIZES = new Set(['sm', 'md']);
const ALLOWED_VARIANTS = new Set(['chip', 'row', 'card']);

export class PlatformWorkItemBadge extends PlatformElement {
    static i18nNamespace = 'platform';

    static override properties: PropertyDeclarations = {
        workItemId: { type: String, attribute: 'work-item-id' },
        item: { attribute: false },
        size: { type: String, reflect: true },
        variant: { type: String, reflect: true },
        openItem: { attribute: false },
        interactive: { type: Boolean },
        showPreview: { type: Boolean, attribute: 'show-preview' },
        embedded: { type: Boolean, reflect: true },
        _previewOpen: { state: true },
        _previewAnchorRect: { state: true },
        _previewPinned: { state: true },
    };
    declare workItemId: string;
    declare item: WorkItemLite | null;
    declare size: string;
    declare variant: string;
    declare openItem?: (id: string) => void;
    declare interactive: boolean;
    declare showPreview: boolean;
    declare embedded: boolean;
    declare _previewOpen: boolean;
    declare _previewAnchorRect: DOMRect | { top: number; left: number; right: number; bottom: number; width: number; height: number } | null;
    declare _previewPinned: boolean;

    private _dismissedFromPreview = false;
    private _previewCloseTimer: number | null;
    private readonly lookup = new WorkItemLookup(this, () => this.item ? '' : this.workItemId);
    private _locale: SelectController<string>;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        surfaceActionStyles,
        css`
            :host {
                display: inline-flex;
                max-width: 100%;
                min-width: 0;
                position: relative;
            }
            .badge {
                display: inline-flex;
                align-items: center;
                gap: var(--space-2);
                min-width: 0;
                max-width: 100%;
                border: 1px solid var(--glass-border-subtle);
                background: var(--glass-tint-subtle);
                color: var(--text-primary);
                border-radius: var(--radius-md);
                padding: var(--space-1) var(--space-2);
                font: inherit;
                text-align: left;
            }
            :host([variant="chip"]) .badge {
                border-radius: var(--radius-full);
            }
            @media (hover: hover) and (pointer: fine) {
                :host([variant="chip"][size="md"]:not([embedded])) .badge {
                    min-block-size: var(--control-height-dense);
                    padding-inline: var(--space-3);
                }
            }
            .chip-state { display: none; }
            @media (forced-colors: active) {
                :host([variant="chip"]) .state-dot { display: none; }
                .chip-state {
                    display: block;
                    font-size: var(--text-xs);
                    overflow-wrap: anywhere;
                }
            }
            :host([variant="row"]) .badge,
            :host([variant="card"]) .badge {
                width: 100%;
                min-height: 48px;
                padding: var(--space-1) var(--space-2);
                border-left: 3px solid var(--work-item-state-open);
                gap: var(--space-3);
            }
            :host([variant="row"]) .badge[data-state="open"],
            :host([variant="card"]) .badge[data-state="open"] {
                border-left-color: var(--work-item-state-open);
            }
            :host([variant="row"]) .badge[data-state="in_progress"],
            :host([variant="card"]) .badge[data-state="in_progress"] {
                border-left-color: var(--work-item-state-in_progress);
            }
            :host([variant="row"]) .badge[data-state="blocked"],
            :host([variant="card"]) .badge[data-state="blocked"] {
                border-left-color: var(--work-item-state-blocked);
            }
            :host([variant="row"]) .badge[data-state="done"],
            :host([variant="card"]) .badge[data-state="done"] {
                border-left-color: var(--work-item-state-done);
            }
            :host([variant="row"]) .badge[data-state="cancelled"],
            :host([variant="card"]) .badge[data-state="cancelled"] {
                border-left-color: var(--work-item-state-cancelled);
            }
            :host([variant="row"]) .badge[data-state="failed"],
            :host([variant="card"]) .badge[data-state="failed"] {
                border-left-color: var(--work-item-state-failed);
            }
            :host([variant="row"]) .badge[data-state="done"],
            :host([variant="card"]) .badge[data-state="done"],
            :host([variant="row"]) .badge[data-state="cancelled"],
            :host([variant="card"]) .badge[data-state="cancelled"] {
                opacity: 0.72;
            }
            :host([variant="card"]) .badge {
                flex-direction: column;
                align-items: stretch;
                gap: var(--space-2);
            }
            .badge.interactive {
                box-shadow: var(--platform-btn-edge);
                transition: var(--motion-transition-colors);
                cursor: pointer;
                --_surface-hover: var(--glass-tint-medium);
            }
            .state-dot {
                width: 8px;
                height: 8px;
                border-radius: 50%;
                flex-shrink: 0;
            }
            .state-dot[data-state="open"] { background: var(--work-item-state-open); }
            .state-dot[data-state="in_progress"] { background: var(--work-item-state-in_progress); }
            .state-dot[data-state="blocked"] { background: var(--work-item-state-blocked); }
            .state-dot[data-state="done"] { background: var(--work-item-state-done); }
            .state-dot[data-state="cancelled"] { background: var(--work-item-state-cancelled); }
            .state-dot[data-state="failed"] { background: var(--work-item-state-failed); }
            .priority-mark {
                width: 6px;
                height: 6px;
                border-radius: 50%;
                flex-shrink: 0;
            }
            .priority-mark[data-priority="high"] { background: var(--work-item-priority-high); }
            .priority-mark[data-priority="urgent"] { background: var(--work-item-priority-urgent); }
            .main {
                min-width: 0;
                flex: 1;
                display: flex;
                flex-direction: column;
                gap: var(--space-1);
            }
            .title-row {
                display: flex;
                align-items: center;
                gap: var(--space-2);
                min-width: 0;
            }
            .title {
                font-size: var(--text-sm);
                font-weight: var(--font-semibold);
                line-height: 1.35;
                letter-spacing: var(--tracking-tight);
                white-space: nowrap;
                overflow: hidden;
                text-overflow: ellipsis;
            }
            .badge[data-state="cancelled"] .title {
                text-decoration: line-through;
                color: var(--text-secondary);
            }
            .meta {
                display: flex;
                align-items: center;
                gap: var(--space-2);
                flex-wrap: wrap;
                color: var(--text-secondary);
                font-size: var(--text-xs);
                line-height: 1.3;
            }
            .pill {
                display: inline-flex;
                align-items: center;
                gap: 4px;
                padding: 3px 8px;
                border-radius: var(--radius-full);
                font-size: var(--text-xs);
                font-weight: var(--font-medium);
                line-height: 1.2;
            }
            .pill[data-state="open"] {
                color: var(--work-item-state-open);
                background: var(--work-item-state-open-subtle);
            }
            .pill[data-state="in_progress"] {
                color: var(--work-item-state-in_progress);
                background: var(--work-item-state-in_progress-subtle);
            }
            .pill[data-state="blocked"] {
                color: var(--work-item-state-blocked);
                background: var(--work-item-state-blocked-subtle);
            }
            .pill[data-state="done"] {
                color: var(--work-item-state-done);
                background: var(--work-item-state-done-subtle);
            }
            .pill[data-state="cancelled"] {
                color: var(--work-item-state-cancelled);
                background: var(--work-item-state-cancelled-subtle);
            }
            .pill[data-state="failed"] {
                color: var(--work-item-state-failed);
                background: var(--work-item-state-failed-subtle);
            }
            .pill.kind {
                color: var(--text-secondary);
                background: var(--glass-tint-medium);
            }
            .card-top {
                display: flex;
                align-items: flex-start;
                gap: var(--space-2);
                width: 100%;
            }
            .card-footer {
                display: flex;
                align-items: center;
                justify-content: space-between;
                gap: var(--space-2);
                width: 100%;
            }
            :host([embedded]) .badge {
                border: none;
                background: transparent;
                padding: 0;
            }
            :host([embedded][variant="row"]) .badge,
            :host([embedded][variant="card"]) .badge {
                border-left: none;
                padding-left: 0;
                min-height: 0;
                gap: var(--space-3);
            }
            :host([embedded][variant="row"]) .state-dot,
            :host([embedded][variant="card"]) .state-dot {
                width: 10px;
                height: 10px;
            }
        `,
    ];

    constructor() {
        super();
        this.workItemId = '';
        this.item = null;
        this.size = 'md';
        this.variant = 'chip';
        this.interactive = false;
        this.showPreview = true;
        this.embedded = false;
        this._previewOpen = false;
        this._previewAnchorRect = null;
        this._previewPinned = false;
        this._previewCloseTimer = null;
        this._locale = this.select((s) => {
            const locale = s.i18n.locale;
            return locale.length > 0 ? locale : 'en';
        });
    }

    override updated(changed: PropertyValues<this>): void {
        super.updated(changed);
        if (this.size && !ALLOWED_SIZES.has(this.size)) {
            throw new Error(`platform-work-item-badge: invalid size "${this.size}"`);
        }
        if (this.variant && !ALLOWED_VARIANTS.has(this.variant)) {
            throw new Error(`platform-work-item-badge: invalid variant "${this.variant}"`);
        }
        if (changed.has('workItemId') || changed.has('showPreview') ||
            (changed.has('item') && changed.get('item')?.work_item_id !== this.item?.work_item_id)) {
            this._onPreviewLeave();
        }
    }

    override disconnectedCallback(): void {
        this._onPreviewLeave();
        super.disconnectedCallback();
    }

    _effectiveWorkItemId() {
        if (this.item && typeof this.item.work_item_id === 'string') {
            return this.item.work_item_id;
        }
        return typeof this.workItemId === 'string' ? this.workItemId : '';
    }

    _formatDue(value: unknown): string {
        if (!isIsoDateLike(value)) {
            return '';
        }
        return formatPlatformDate(value, this._locale.value, { day: '2-digit', month: 'short' });
    }

    _onClick() {
        if (!this.interactive) return;
        this._onPreviewOpen();
    }

    _onMouseEnter(event?: PointerEvent) {
        if (!this.showPreview || event?.pointerType === 'touch') {
            return;
        }
        if (this._previewCloseTimer !== null) {
            clearTimeout(this._previewCloseTimer);
            this._previewCloseTimer = null;
        }
        const rect = this.getBoundingClientRect();
        this._previewAnchorRect = {
            top: rect.top,
            left: rect.left,
            right: rect.right,
            bottom: rect.bottom,
            width: rect.width,
            height: rect.height,
        };
        this._previewOpen = true;
    }

    _onMouseLeave() {
        if (!this.showPreview || this._previewPinned) {
            return;
        }
        this._schedulePreviewClose();
    }

    _schedulePreviewClose() {
        if (this._previewCloseTimer !== null) {
            clearTimeout(this._previewCloseTimer);
        }
        this._previewCloseTimer = window.setTimeout(() => {
            this._previewCloseTimer = null;
            if (!this._previewPinned) {
                this._previewOpen = false;
            }
        }, 120);
    }

    _onPreviewEnter() {
        this._previewPinned = true;
        if (this._previewCloseTimer !== null) {
            clearTimeout(this._previewCloseTimer);
            this._previewCloseTimer = null;
        }
    }

    _onPreviewLeave() {
        if (this._previewCloseTimer !== null) clearTimeout(this._previewCloseTimer);
        this._previewCloseTimer = null;
        this._previewPinned = false;
        this._previewOpen = false;
    }

    _onPreviewOpen() {
        const id = this._effectiveWorkItemId();
        if (!id) {
            throw new Error('platform-work-item-badge: work_item_id required for open');
        }
        this._onPreviewLeave();
        if (this.openItem) {
            this.shadowRoot?.querySelector('button')?.focus({ preventScroll: true });
            this.openItem(id);
        } else {
            openWorkItemDetail(id, this.bus, { mode: 'page' });
        }
    }

    _renderMeta(item: WorkItemLite) {
        const priority = typeof item.priority === 'string' ? item.priority : 'normal';
        const kind = typeof item.kind === 'string' ? item.kind : 'generic';
        const due = this._formatDue(item.due_date);
        const assigneeUserId = workItemAssigneeUserId(item);
        const showPriority = priority === 'high' || priority === 'urgent';
        return html`
            <div class="meta">
                ${isWorkItemState(item.state) ? html`<span class="pill" data-state=${item.state}>
                    ${this.t(`work_item_badge.state.${item.state}`)}
                </span>` : nothing}
                <span class="pill kind">${this.t(`work_item_badge.kind.${kind}`)}</span>
                ${showPriority ? html`
                    <span
                        class="priority-mark"
                        data-priority=${priority}
                        title=${this.t(`work_item_badge.priority.${priority}`)}
                    ></span>
                ` : null}
                ${due ? html`<span>${due}</span>` : null}
                ${assigneeUserId
                    ? html`<platform-user-chip user-id=${assigneeUserId} size="sm" .interactive=${false}></platform-user-chip>`
                    : null}
            </div>
        `;
    }

    override render(): TemplateResult {
        const id = this._effectiveWorkItemId();
        if (!id) {
            throw new Error('platform-work-item-badge: work-item-id or .item required');
        }
        const item = this.item ?? this.lookup.value;
        const loading = item === null && this.lookup.busy;
        const state = isWorkItemState(item?.state) ? item.state : nothing;
        const chipState = this.variant === 'chip' && state !== nothing ? this.t(`work_item_badge.state.${state}`) : nothing;
        const dot = state === nothing ? nothing : html`<span class="state-dot" data-state=${state}
            title=${chipState} aria-hidden="true"></span>`;
        const title = loading ? this.t('work_item_badge.loading') : item?.title || this.t('work_item_preview.not_found');
        const interactiveClass = this.interactive && item ? 'interactive' : '';
        const body = this.variant === 'card'
            ? html`
                <div class="card-top">
                    ${dot}
                    <div class="main">
                        <div class="title-row"><span class="title">${title}</span></div>
                        ${item ? this._renderMeta(item) : null}
                    </div>
                </div>
            `
            : html`
                ${dot}
                <div class="main">
                    <div class="title-row"><span class="title"><slot name="label">${title}</slot></span></div>
                    ${chipState === nothing ? nothing : html`<span id="chip-state" class="chip-state">${chipState}</span>`}
                    ${this.variant !== 'chip' && item ? this._renderMeta(item) : null}
                </div>
            `;
        return html`
            <button
                type="button"
                class="badge surface-action ${interactiveClass}"
                data-state=${state}
                aria-busy=${String(loading)}
                aria-describedby=${chipState === nothing ? nothing : 'chip-state'}
                ?disabled=${!this.interactive || !item}
                @click=${this._onClick}
                @focus=${(event: FocusEvent) => {
                    if (this._dismissedFromPreview) {
                        this._dismissedFromPreview = false;
                        return;
                    }
                    if (event.target instanceof Element && event.target.matches(':focus-visible')) this._onMouseEnter();
                }}
                @blur=${this._onMouseLeave}
                @pointerenter=${this._onMouseEnter}
                @pointerleave=${this._onMouseLeave}
            >
                ${body}
            </button>
            ${this.showPreview ? html`<platform-work-item-preview
                ?preview-open=${this._previewOpen && item !== null}
                @hover-card-dismiss=${() => {
                    this._dismissedFromPreview = this.shadowRoot?.activeElement?.localName === 'platform-work-item-preview';
                    this._onPreviewLeave();
                }}
                work-item-id=${id}
                .item=${item}
                .anchorRect=${this._previewAnchorRect}
                @preview-enter=${this._onPreviewEnter}
                @preview-leave=${this._onPreviewLeave}
                @open=${this._onPreviewOpen}
            ></platform-work-item-preview>` : nothing}
        `;
    }
}

customElements.define('platform-work-item-badge', PlatformWorkItemBadge);
