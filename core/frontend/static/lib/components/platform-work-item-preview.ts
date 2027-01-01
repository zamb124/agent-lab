import { html, css, nothing } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, TemplateResult } from 'lit';
import { workItemStateStyles } from '../styles/shared/work-item-state.styles.js';
import { PlatformElement } from '../platform-element/index.js';
import './platform-spinner.js';
import './platform-hover-card.js';
import { hoverPreviewStyles, renderPreviewFooter } from './hover-preview.js';
import './platform-user-chip.js';
import { formatPlatformDate } from '../utils/format-platform-date.js';
import { isIsoDateLike, isWorkItemState, workItemAssigneeUserId, type WorkItemLite } from '../utils/work-item-display.js';
import { WorkItemLookup } from '../base/work-item-lookup.js';
import type { SelectController } from '../events/select-controller.js';

const PREVIEW_WIDTH = 360;

export class PlatformWorkItemPreview extends PlatformElement {
    static i18nNamespace = 'platform';

    static override properties: PropertyDeclarations = {
        previewOpen: { type: Boolean, reflect: true, attribute: 'preview-open' },
        workItemId: { type: String, attribute: 'work-item-id' },
        item: { attribute: false },
        anchorRect: { attribute: false },
    };

    constructor() {
        super();
        this.previewOpen = false;
        this.workItemId = '';
        this.item = null;
        this.anchorRect = null;
        this._locale = this.select((s) => {
            const locale = s.i18n.locale;
            return locale.length > 0 ? locale : 'en';
        });
    }

    _formatDate(value: unknown): string {
        if (!isIsoDateLike(value)) {
            return '';
        }
        return formatPlatformDate(value, this._locale.value, { day: '2-digit', month: 'short', year: 'numeric' });
    }

    _description(item: WorkItemLite | null): string {
        const text = item && typeof item.description === 'string' ? item.description.trim() : '';
        if (text.length <= 180) {
            return text;
        }
        return `${text.slice(0, 180)}...`;
    }

    _emitOpen(): void {
        if (typeof this.workItemId !== 'string' || this.workItemId.length === 0) {
            return;
        }
        this.emit('open', { workItemId: this.workItemId });
    }

    _renderCardBody(item: WorkItemLite | null): TemplateResult {
        const description = item ? this._description(item) : '';
        const loading = item === null && this.lookup.busy;
        return item
            ? html`
                <div class="preview__header">
                    ${isWorkItemState(item.state)
                        ? html`<span class="state-dot" data-state=${item.state} aria-hidden="true"></span>` : nothing}
                    <div class="preview__meta">
                        <p class="preview__title">${item.title}</p>
                        <div class="preview__sub">
                            ${isWorkItemState(item.state) ? html`
                                <span class="pill" data-state=${item.state}>
                                    ${this.t(`work_item_badge.state.${item.state}`)}
                                </span>` : nothing}
                            <span class="pill kind">
                                ${this.t(`work_item_badge.kind.${item.kind}`)}
                            </span>
                            ${item.priority === 'high' || item.priority === 'urgent'
                                ? html`<span class="pill kind">
                                    ${this.t(`work_item_badge.priority.${item.priority}`)}
                                </span>`
                                : null}
                            ${isIsoDateLike(item.due_date) ? html`<span>${this._formatDate(item.due_date)}</span>` : null}
                        </div>
                    </div>
                </div>
                ${workItemAssigneeUserId(item)
                    ? html`<platform-user-chip user-id=${workItemAssigneeUserId(item)} size="sm" .interactive=${false}></platform-user-chip>`
                    : null}
                ${description.length > 0
                    ? html`<p class="preview__description">${description}</p>`
                    : null}
                ${renderPreviewFooter(this.t('work_item_preview.open'), () => this._emitOpen())}
            `
            : html`
                <div class="preview__center">
                    ${loading
                        ? html`<platform-spinner size="xs"></platform-spinner>`
                        : this.t('work_item_preview.not_found')}
                </div>
            `;
    }

    override render(): TemplateResult {
        const item = this.item ?? this.lookup.value;
        return html`
            <platform-hover-card interactive
                ?open=${this.previewOpen}
                .anchor=${this.anchorRect}
                width=${PREVIEW_WIDTH}
                @hover-card-enter=${() => this.emit('preview-enter')}
                @hover-card-leave=${() => this.emit('preview-leave')}
            >
                ${this.previewOpen
                    ? html`<div
                          class="preview"
                          data-state=${isWorkItemState(item?.state) ? item.state : nothing}
                      >${this._renderCardBody(item)}</div>`
                    : nothing}
            </platform-hover-card>
        `;
    }
    declare previewOpen: boolean;
    declare workItemId: string;
    declare item: WorkItemLite | null;
    declare anchorRect: { x: number; y: number; width: number; height: number } | null;

    private readonly lookup = new WorkItemLookup(this, () => this.previewOpen && !this.item ? this.workItemId : '');
    private _locale: SelectController<string>;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        workItemStateStyles,
        hoverPreviewStyles,
        css`
            .preview {
                border-inline-start: 3px solid var(--_state-color, var(--border-subtle));
                padding-inline-start: var(--space-3);
            }
            .preview[data-state="cancelled"] .preview__title {
                text-decoration: line-through;
                color: var(--text-secondary);
            }
        `,
    ];
}

customElements.define('platform-work-item-preview', PlatformWorkItemPreview);
