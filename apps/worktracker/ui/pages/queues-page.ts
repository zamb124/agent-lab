/**
 * QueuesPage — очереди задач (операторские и общие).
 */

import { cardFrame } from '@platform/lib/styles/shared/glass.styles.js';
import { responsiveColumns } from '@platform/lib/styles/shared/grid.styles.js';
import { iconTile } from '@platform/lib/styles/shared/icon-tile.styles.js';
import { ChangedEntries } from '@platform/lib/platform-element/change-highlight.js';
import { changeStyles } from '@platform/lib/styles/shared/records.styles.js';
import { html, css } from 'lit';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import { isSupportQueue } from '@platform/lib/utils/work-item-state.js';
import { buttonStyles } from '@platform/lib/styles/shared/button.styles.js';
import '@platform/lib/components/layout/page-header.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-empty-state.js';
import '@platform/lib/components/fields/platform-field.js';
import '@platform/lib/components/platform-button.js';

export class WorktrackerQueuesPage extends PlatformPage {
    static i18nNamespace = 'worktracker';
    declare _name: string;
    declare _slug: string;
    declare _showCreate: boolean;


    static override properties = {
        _name: { state: true },
        _slug: { state: true },
        _showCreate: { state: true },
    };

    static override styles = [
        PlatformPage.styles,
        buttonStyles,
        css`
            :host {
                display: flex;
                flex-direction: column;
                min-height: 0;
                flex: 1;
                width: 100%;
            }
            .create-card {
                ${cardFrame}
                margin-bottom: var(--space-5);
                padding: var(--space-4);
                border: 1px solid var(--glass-border-subtle);
                background: var(--glass-tint-subtle);
            }
            .create-grid {
                display: grid;
                gap: var(--space-3);
                ${responsiveColumns('auto-fit', 220)}
            }
            .create-actions {
                display: flex;
                justify-content: flex-end;
                gap: var(--space-2);
                margin-top: var(--space-4);
            }
            .queue-list {
                display: flex;
                flex-direction: column;
                border: 1px solid var(--glass-border-subtle);
                border-radius: var(--radius-lg);
                overflow: hidden;
                background: var(--glass-tint-subtle);
            }
            .queue-row {
                display: flex;
                align-items: center;
                gap: var(--space-3);
                width: 100%;
                padding: var(--space-3) var(--space-4);
                border: 0;
                border-bottom: 1px solid var(--glass-border-subtle);
                background: transparent;
                color: inherit;
                text-align: left;
                cursor: pointer;
                transition: background 120ms ease;
            }
            .queue-row:last-child {
                border-bottom: 0;
            }
            .queue-row:hover {
                background: var(--glass-tint-medium);
            }
            .queue-icon {
                ${iconTile(36)}
                background: var(--accent-subtle);
                color: var(--accent);
            }
            .queue-meta {
                flex: 1;
                min-width: 0;
            }
            .queue-name {
                display: block;
                font-weight: var(--font-semibold);
                font-size: var(--text-sm);
                color: var(--text-primary);
            }
            .queue-slug {
                display: block;
                margin-top: 2px;
                font-size: var(--text-xs);
                color: var(--text-tertiary);
                font-family: var(--font-mono);
            }
            platform-empty-state { margin-top: var(--space-8); }
            .access-hint {
                display: flex;
                gap: var(--space-2);
                align-items: flex-start;
                max-width: 70ch;
                margin: 0 0 var(--space-4);
                font-size: var(--text-sm);
                color: var(--text-secondary);
            }
            .access-hint platform-icon { flex-shrink: 0; color: var(--accent); }
        `,
        changeStyles,
    ];

    private readonly _queues = this.useResource('worktracker/work_queues', {autoload: true});
    private readonly company = this.select(s => s.auth.activeCompanyId);

    constructor() {
        super();
        this._name = '';
        this._slug = '';
        this._showCreate = false;
    }

    private _openQueue(workQueueId: string) {
        this.navigate('queue_detail', { workQueueId });
    }

    private _toggleCreate() {
        this._showCreate = !this._showCreate;
        if (!this._showCreate) {
            this._name = '';
            this._slug = '';
        }
    }

    private _create() {
        const name = this._name.trim();
        const slug = this._slug.trim();
        if (!name || !slug) {
            return;
        }
        this._queues.create({ name, slug });
        this._name = '';
        this._slug = '';
        this._showCreate = false;
    }

    private readonly changes = new ChangedEntries(this);

    override updated() {
        this.changes.revealOnce(id => this.renderRoot.querySelector<HTMLElement>(`[data-entry="${CSS.escape(id)}"]`));
    }

    override render() {
        const queues = this._queues.items;
        this.changes.observeList(String(this.company.value), this._queues.state, 'work_queue_id', ['name', 'work_queue_slug']);
        return html`
            <page-header .title=${this.t('queues_page.title')}>
                <platform-button slot="actions" icon="plus" variant="primary"
                    aria-label=${this.t('queues_page.create')}
                    aria-expanded=${this._showCreate}
                    @click=${() => this._toggleCreate()}
                ></platform-button>
            </page-header>
            ${this._showCreate ? html`
                <section class="create-card">
                    <div class="create-grid">
                        <platform-field
                            type="string"
                            mode="edit"
                            .label=${this.t('queues_page.label_name')}
                            .value=${this._name}
                            @change=${(e: CustomEvent<{ value?: unknown }>) => {
                                this._name = e.detail && typeof e.detail.value === 'string' ? e.detail.value : '';
                            }}
                        ></platform-field>
                        <platform-field
                            type="string"
                            mode="edit"
                            .label=${this.t('queues_page.label_slug')}
                            .value=${this._slug}
                            @change=${(e: CustomEvent<{ value?: unknown }>) => {
                                this._slug = e.detail && typeof e.detail.value === 'string' ? e.detail.value : '';
                            }}
                        ></platform-field>
                    </div>
                    <div class="create-actions">
                        <button type="button" class="btn btn-ghost btn-sm" @click=${() => this._toggleCreate()}>
                            ${this.t('work_item_create_modal.cancel')}
                        </button>
                        <button type="button" class="btn btn-primary btn-sm" @click=${() => this._create()}>
                            ${this.t('queues_page.create')}
                        </button>
                    </div>
                </section>
            ` : ''}
            ${this.company.value === 'system' && !this._queues.loading && !this._queues.error && !queues.some(isSupportQueue)
                ? html`<p class="access-hint" role="status">
                    <platform-icon name="help" size="18"></platform-icon>
                    ${this.t('work_item.support_access', null, 'platform')}
                </p>` : null}
            ${this.changes.removalNotice(this.t('list_removed', null, 'platform'))}
            ${this._queues.loading ? html`<platform-empty-state loading></platform-empty-state>`
            : this._queues.error ? html`<section role="alert">
                ${this.t('queue_detail_page.load_failed')}
                <platform-button variant="ghost" @click=${() => this._queues.load({})}>
                    ${this.t('work_item.retry', null, 'platform')}
                </platform-button></section>`
            : queues.length > 0 ? html`
                <div class="queue-list">
                    ${queues.map(q => html`
                        <button type="button" class="queue-row" data-entry=${q.work_queue_id}
                            ?data-remote-change=${this.changes.has(q.work_queue_id)}
                            @click=${() => this._openQueue(q.work_queue_id)}>
                            <span class="queue-icon">
                                <platform-icon name="layers" size="18"></platform-icon>
                            </span>
                            <span class="queue-meta">
                                <span class="queue-name">${q.name}</span>
                                <span class="queue-slug">${q.work_queue_slug}</span>
                            </span>
                            <platform-icon name="chevron-right" size="16"></platform-icon>
                        </button>
                    `)}
                </div>
            ` : html`<platform-empty-state icon="layers" title=${this.t('queues_page.empty')}></platform-empty-state>`}
        `;
    }
}

customElements.define('worktracker-queues-page', WorktrackerQueuesPage);
