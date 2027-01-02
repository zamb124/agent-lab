/**
 * Список переводов склада.
 */

import { stockStateLabel } from '../_helpers/stock-names.js';
import { html } from 'lit';
import { ChangedEntries } from '@platform/lib/platform-element/change-highlight.js';
import { changeStyles } from '@platform/lib/styles/shared/records.styles.js';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import type { ResourceController } from '@platform/lib/base/use-resource.js';
import '@platform/lib/components/layout/page-header.js';
import '@platform/lib/components/platform-empty-state.js';
import { stockPageStyles } from '../styles/stock-page.styles.js';

export class StockTransfersPage extends PlatformPage {
    static i18nNamespace = 'stock';

    private _transfers: ResourceController;

    static override styles = [
        PlatformPage.styles,
        stockPageStyles,
        changeStyles,
    ];

    constructor() {
        super();
        this._transfers = this.useResource('stock/transfers', { autoload: true });
    }


    private _open(event: Event) {
        const target = event.currentTarget;
        if (!(target instanceof HTMLElement)) {
            return;
        }
        const id = target.getAttribute('data-id');
        if (typeof id === 'string' && id !== '') {
            this.navigate('stock_transfer', { transferId: id });
        }
    }

    private readonly changes = new ChangedEntries(this);
    private readonly company = this.select(s => s.auth.activeCompanyId);

    override updated() {
        this.changes.revealOnce(id => this.renderRoot.querySelector<HTMLElement>(`tr[data-id="${CSS.escape(id)}"]`));
    }

    override render() {
        this.changes.observeList(String(this.company.value), this._transfers.state, 'transfer_id',
            ['name', 'state', 'scheduled_at']);
        const items = this._transfers.items;
        return html`
            <div class="wrap">
                <page-header title=${this.t('transfers.title')}></page-header>
                ${this._transfers.loading
                    ? html`<platform-empty-state loading></platform-empty-state>`
                    : html`
                        <div class="records-table-scroll">
                        ${items.length === 0
                            ? html`<platform-empty-state icon="truck" title=${this.t('transfers.empty')}></platform-empty-state>`
                            : html`
                                <table class="records-table">
                                    <thead><tr>
                                        <th>${this.t('fields.name')}</th>
                                        <th>${this.t('fields.state')}</th>
                                        <th>${this.t('fields.scheduled')}</th>
                                    </tr></thead>
                                    <tbody>
                                        ${items.map((row) => html`
                                            <tr ?data-remote-change=${this.changes.has(String(row.transfer_id))} class="clickable" data-id=${row.transfer_id === undefined || row.transfer_id === null ? '' : String(row.transfer_id)} @click=${(event: Event) => this._open(event)}>
                                                <td data-label=${this.t('fields.name')}>${row.name}</td>
                                                <td data-label=${this.t('fields.state')}>${stockStateLabel(this, row.state)}</td>
                                                <td data-label=${this.t('fields.scheduled')}>${typeof row.scheduled_at === 'string' ? row.scheduled_at : ''}</td>
                                            </tr>
                                        `)}
                                    </tbody>
                                </table>
                            `}
                        </div>
                    `}
            </div>
        `;
    }
}

customElements.define('stock-transfers-page', StockTransfersPage);
