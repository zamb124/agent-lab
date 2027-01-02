import { progressStyles, renderMeter } from '@platform/lib/components/progress.js';
import { renderSemanticIndex } from './semantic-index-indicator.js';
import { ChangedEntries } from '@platform/lib/platform-element/change-highlight.js';
import { changeStyles } from '@platform/lib/styles/shared/records.styles.js';
import { html, css, nothing } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import '@platform/lib/components/platform-icon.js';
import { relatedEntityCardSharedStyles } from '../styles/related-entity-card.styles.js';
import {
    entityDisplayIconName,
    relatedSubtitle,
    relatedTone,
    assistantJournal,
    journalStyles,
    splitAssistantJournal,
} from '../_helpers/related-entity-presenter.js';
import type {
    CSSResultGroup,
    PropertyDeclarations,
    TemplateResult,
} from 'lit';
import { isPlainRecord } from '@platform/lib/events/payload.js';

export class NetworkleRelatedNeighborRows extends PlatformElement {
    static i18nNamespace = 'networkle';
    declare scope: string | null;
    declare rows: unknown[];
    declare entityTypeRows: unknown[];
    declare emptyText: string;
    declare showRemove: boolean;

    static override styles: CSSResultGroup = [
        progressStyles,
        css`
            .neighbor-metric {
                display: grid;
                min-width: 0;
                gap: var(--space-1);
                margin-top: 2px;
                font-size: var(--text-xs);
                font-weight: 600;
                color: var(--text-secondary);
                --progress-fill: linear-gradient(90deg, var(--accent), var(--accent-tertiary));
            }
            .metric-label {
                overflow: hidden;
                text-overflow: ellipsis;
            }
            :host {
                display: block;
                width: 100%;
                max-width: 100%;
                min-width: 0;
                box-sizing: border-box;
            }
        `,
        relatedEntityCardSharedStyles,
        journalStyles,
        changeStyles,
    ];

    private readonly changes = new ChangedEntries(this);
    static override properties: PropertyDeclarations = {
        scope: { attribute: false },
        rows: { type: Array, attribute: false },
        entityTypeRows: { type: Array, attribute: false },
        emptyText: { type: String, attribute: 'empty-text' },
        showRemove: { type: Boolean, attribute: 'show-remove' },
    };

    constructor() {
        super();
        this.scope = null;
        this.rows = [];
        this.entityTypeRows = [];
        this.emptyText = '';
        this.showRemove = false;
    }

    _thumbEntity(row: { otherEntity?: unknown; otherId?: unknown }): Record<string, unknown> {
        const other = row.otherEntity;
        if (other != null && typeof other === 'object') {
            if (!isPlainRecord(other)) {
                throw new Error('networkle-related-neighbor-rows: otherEntity must be an object');
            }
            const entity: Record<string, unknown> = {};
            for (const [key, field] of Object.entries(other)) entity[key] = field;
            return entity;
        }
        return { entity_id: row.otherId as string, entity_type: '' };
    }

    _onOpen(row: { otherId?: unknown; otherEntity?: unknown } | null) {
        if (!row || typeof row.otherId !== 'string' || row.otherId.length === 0) {
            return;
        }
        const thumb = this._thumbEntity(row);
        const entityType = thumb && typeof thumb.entity_type === 'string' ? thumb.entity_type.trim() : '';
        this.emit('entity-open', { entityId: row.otherId, entity_type: entityType });
    }

    _onRemove(relationshipId: unknown, event: Event) {
        event.preventDefault();
        event.stopPropagation();
        if (typeof relationshipId !== 'string' || relationshipId.length === 0) return;
        this.emit('relationship-remove', { relationshipId });
    }

    private _metric(key: 'neighbor_row.semantic_match' | 'neighbor_row.link_confidence', value: unknown) {
        if (typeof value !== 'number' || !Number.isFinite(value)) return nothing;
        const percent = Math.round(Math.max(0, Math.min(100, value)));
        return html`
            <span class="neighbor-metric">
                <span class="metric-label">${this.t(key, { percent: String(percent) })}</span>
                ${renderMeter(null, percent, key === 'neighbor_row.link_confidence' ? 'success' : undefined)}
            </span>
        `;
    }

    override render(): TemplateResult {
        if (!Array.isArray(this.rows)) {
            throw new Error('networkle-related-neighbor-rows: rows must be an array');
        }
        const {primary, journal} = splitAssistantJournal(this.rows, row => isPlainRecord(row) ? row.otherEntity : null);
        if (this.scope) {
            this.changes.observe(this.scope, primary,
                row => isPlainRecord(row) ? String(row.relationshipId) : '',
                row => isPlainRecord(row) ? JSON.stringify([row.relationshipTypeLabel, row.directionText]) : '');
        } else this.changes.clear();
        const notice = this.changes.removalNotice(this.t('list_removed', null, 'platform'));
        return html`
            ${notice}
            ${primary.length ? this.renderRows(primary)
                : html`<div class="related-empty">${this.emptyText}</div>`}
            ${assistantJournal(this, journal.length, () => this.renderRows(journal))}
        `;
    }

    override updated() {
        this.changes.revealOnce(id => this.renderRoot.querySelector<HTMLElement>(`[data-link="${CSS.escape(id)}"]`));
    }

    private renderRows(rows: unknown[]) {
        return html`
            <div class="neighbor-rows">
                ${rows.map((raw) => {
                    if (!isPlainRecord(raw)) {
                        throw new Error('networkle-related-neighbor-rows: row must be an object');
                    }
                    const row = raw;
                    if (!row || typeof row.relationshipId !== 'string' || row.relationshipId.length === 0) {
                        throw new Error('networkle-related-neighbor-rows: row.relationshipId required');
                    }
                    if (typeof row.otherId !== 'string' || row.otherId.length === 0) {
                        throw new Error('networkle-related-neighbor-rows: row.otherId required');
                    }
                    if (typeof row.relationshipTypeLabel !== 'string') {
                        throw new Error('networkle-related-neighbor-rows: row.relationshipTypeLabel required');
                    }
                    if (typeof row.directionText !== 'string') {
                        throw new Error('networkle-related-neighbor-rows: row.directionText required');
                    }
                    const thumb = this._thumbEntity(row);
                    const tone = relatedTone(thumb);
                    const iconName = entityDisplayIconName(thumb, this.entityTypeRows);
                    const name = thumb.name && typeof thumb.name === 'string' && thumb.name.length > 0
                        ? thumb.name
                        : row.otherId;
                    const sub = relatedSubtitle(thumb, this.entityTypeRows);
                    return html`
                        <div class="neighbor-line">
                            <button
                                type="button"
                                data-link=${row.relationshipId}
                                ?data-remote-change=${this.changes.has(row.relationshipId)}
                                class="related-card tone-${tone}"
                                @click=${() => this._onOpen(row)}
                            >
                                <span class="related-icon">
                                    <platform-icon name=${iconName} size="32"></platform-icon>
                                </span>
                                <span class="related-body">
                                    <p class="related-name">${name}</p>
                                    ${sub.length > 0 ? html`<p class="related-position">${sub}</p>` : ''}
                                    <p class="relationship-meta">
                                        <span class="relationship-type">${row.relationshipTypeLabel}</span>
                                        <span>${row.directionText}</span>
                                    </p>
                                    ${this._metric('neighbor_row.link_confidence', row.confidencePercent)}
                                    ${this._metric('neighbor_row.semantic_match', row.scorePercent)}
                                </span>
                            </button>
                            ${renderSemanticIndex(thumb?.semantic_text_index_status, key => this.t(key), 'neighbor')}
                            ${this.showRemove
                                ? html`
                                    <button
                                        type="button"
                                        class="neighbor-remove"
                                        ?disabled=${row.removeDisabled === true}
                                        title=${this.t('entity_modal.action_remove_relationship')}
                                        @click=${(e: Event) => this._onRemove(row.relationshipId, e)}
                                    >
                                        <platform-icon name="trash" size="14"></platform-icon>
                                    </button>
                                `
                                : ''}
                        </div>
                    `;
                })}
            </div>
        `;
    }
}

customElements.define('networkle-related-neighbor-rows', NetworkleRelatedNeighborRows);
