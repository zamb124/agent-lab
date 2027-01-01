/**
 * Страница billing — подписка, usage и история транзакций.
 *
 * Источники (apps/frontend/api/billing.py):
 *   - subscription: BillingSubscription (plan, balance, available_balance, router_held, monthly_budget, current_month_spent, billing_period_start)
 *   - usage:        BillingUsage (total_cost, total_calls, by_resource, by_user)
 *   - history:      OffsetPage of TransactionResponse (created_at, amount, status, payment_provider, metadata)
 *
 * Действия:
 *   - кнопка «Top up» открывает FrontendTopupModal
 *   - кнопки «Change plan» (free/basic/premium/enterprise) — billingPlanChangeOp
 */
import '@platform/lib/components/platform-price-chip.js';
import { instantMilliseconds } from '@platform/lib/utils/instant.js';
import { formatPlatformDate, formatPlatformDateTime } from '@platform/lib/utils/format-platform-date.js';
import { renderSandboxTime, sandboxTimeStyles } from '@platform/lib/components/sandbox-time.js';
import { renderMeter } from '@platform/lib/components/progress.js';
import { renderSupportLink } from '@platform/lib/components/support-link.js';
import { statusTagStyles } from '../../styles/frontend-shared.styles.js';
import { html, css, nothing } from 'lit';
import { billingReadOnly, canTopup, invoiceDownloadUrl, topupOptions } from '../../app/billing-access.js';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import '@platform/lib/components/layout/page-header.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-metric-card.js';
import { responsiveTableStyles } from '@platform/lib/styles/shared/records.styles.js';
import '@platform/lib/components/platform-empty-state.js';
import '@platform/lib/components/platform-user-chip.js';
import { isI18nBundleReady } from '@platform/lib/events/effects/i18n.effect.js';
import { formatBillingRub } from '@platform/lib/utils/company-prices.js';
import { FrontendTopupModal } from '../../modals/topup-modal.js';
import type {CSSResultGroup, TemplateResult} from 'lit';
import type { OpController } from '@platform/lib/base/use-resource.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';

const PLAN_KEYS = Object.freeze(['free', 'basic', 'premium', 'enterprise']);

function shownCount(value: unknown): number | string {
    if (typeof value === 'number' && Number.isFinite(value)) return value;
    if (typeof value === 'string' && value.length > 0) return value;
    return 0;
}

function usageRows(value: unknown): Array<[string, Record<string, unknown>]> {
    if (value == null) return [];
    if (!isPlainRecord(value)) {
        throw new Error('billing-page: usage map must be an object');
    }
    const rows: Array<[string, Record<string, unknown>]> = [];
    for (const [key, field] of Object.entries(value)) {
        if (!isPlainRecord(field)) {
            throw new Error('billing-page: usage row must be an object');
        }
        rows.push([key, field]);
    }
    return rows;
}

function historyItems(value: unknown): Record<string, unknown>[] {
    if (value == null) return [];
    if (!isPlainRecord(value) || !Array.isArray(value.items)) {
        throw new Error('billing-page: history items required');
    }
    const items: Record<string, unknown>[] = [];
    for (const row of value.items) {
        if (!isPlainRecord(row)) {
            throw new Error('billing-page: history item must be an object');
        }
        const item: Record<string, unknown> = {};
        for (const [key, field] of Object.entries(row)) item[key] = field;
        items.push(item);
    }
    return items;
}

function positiveAmount(value: number | string | null | undefined): boolean {
    if (value === undefined || value === null || value === '') return false;
    const amount = Number(value);
    return Number.isFinite(amount) && amount > 0;
}

function moneyField(value: unknown): number | string | null | undefined {
    if (value === undefined || value === null || typeof value === 'number' || typeof value === 'string') {
        return value;
    }
    throw new Error('billing-page: amount must be a number or string');
}

function _percent(spent: number | string | null | undefined, budget: number | string | null | undefined): number | null {
    if (spent == null || !budget || Number(budget) <= 0) return null;
    return Math.min(100, Math.round((Number(spent) / Number(budget)) * 100));
}


export class FrontendBillingPage extends PlatformPage {
    static i18nNamespace = 'billing';

    static override styles: CSSResultGroup = [
        PlatformPage.styles,
        statusTagStyles,
        sandboxTimeStyles,
        responsiveTableStyles,
        css`
            :host { display: block; }
            .price-grid {
                display: grid;
                grid-template-columns: repeat(auto-fit, minmax(min(100%, 20rem), 1fr));
                gap: var(--space-2) var(--space-4);
                margin-block-start: var(--space-3);
            }
            .price-grid platform-price-chip { border-bottom: 1px solid var(--border-subtle); }
            .grid {
                display: grid;
                grid-template-columns: repeat(auto-fit, minmax(min(100%, 13rem), 1fr));
                gap: var(--page-card-gap);
                margin-block: var(--space-3);
            }
            @media (max-width: 599px) {
                .grid { grid-template-columns: repeat(auto-fit, minmax(min(100%, 10.5rem), 1fr)); }
            }
            .stat-meta { font-size: var(--text-xs); color: var(--text-tertiary); }

            .plan-row .btn[aria-current="true"] {
                color: var(--selection-text);
                background: var(--selection-bg);
                border-color: var(--selection-stroke);
                opacity: 1;
            }

            .plan-row {
                display: grid;
                gap: var(--space-1);
                grid-template-columns: repeat(4, minmax(0, 1fr));
            }
            .plan-row .btn { padding-inline: var(--space-1); white-space: normal; overflow-wrap: anywhere; }
            @media (max-width: 640px) {
                .plan-row { grid-template-columns: repeat(2, minmax(0, 1fr)); }
                .plan-row .btn { font-size: var(--text-sm); }
            }

            section:has(> h3) { margin-top: var(--page-section-gap); }
            .sandbox-time { margin-block-end: var(--space-3); }
            section h3 {
                color: var(--text-primary);
                font-size: var(--text-lg);
                margin: 0 0 var(--space-3) 0;
            }

            .history { margin-block-start:var(--page-section-gap); }
            .history-bar, .history-controls {
                display:flex;align-items:center;gap:var(--space-2);flex-wrap:wrap;
            }
            .history-bar { justify-content:space-between;margin-block-end:var(--space-3); }
            .history-bar h3 { margin:0; }
            .history-controls { margin-inline-start:auto; }
            .receipt-hint {
                display:flex;
                align-items:center;
                flex-wrap:wrap;
                column-gap:var(--space-3);
                margin:0 0 var(--space-2);
                color:var(--text-secondary);
                font-size:var(--text-sm);
                text-wrap:pretty;
            }
            .history-bar .btn { min-height:48px;min-width:48px; }
            .history-refresh { order:1; }
            @media (max-width:640px) {
                .history-bar { display:grid;grid-template-columns: minmax(0, 1fr) auto; }
                .history-refresh { grid-column:2;grid-row:1; }
                .history-controls { grid-column:1 / -1;margin-inline-start:0; }
                .history-controls .btn { flex:1;padding-inline:var(--space-1); }
            }
            .records-table .num { font-variant-numeric: tabular-nums; }
            .records-table .invoice-id {word-break:break-all;user-select:all;font-size:var(--text-xs)}
            .records-table .receipt-documents {display:flex;flex-direction:column;align-items:flex-start;min-width:0}
            .records-table .receipt-message {max-width:28ch;color:var(--text-secondary);font-size:var(--text-sm)}
            .records-table .receipt-links {display:flex;flex-wrap:wrap;gap:var(--space-2)}
            .records-table a[download], .history .receipt-link {
                display:inline-flex;align-items:center;gap:var(--space-1);min-height:48px;min-width:48px;
                color:var(--accent);text-decoration:underline;text-underline-offset:3px}
            @media (min-width: 768px) {
                .records-table .num { text-align: end; }
            }
        `,
    ];

    constructor() {
        super();
        this._subscription = this.useOp('frontend/billing_subscription');
        this._usage = this.useOp('frontend/billing_usage');
        this._history = this.useOp('frontend/billing_history');
        this._planChange = billingReadOnly ? null : this.useOp('frontend/billing_plan_change');
        this._locale = this.select((s) => {
            const locale = s.i18n.locale;
            if (locale.length === 0) {
                throw new Error('billing-page: locale required');
            }
            return locale;
        });
        this._routerSearch = this.select((s) => s.router.search);
        this._i18nReady = this.select((s) => isI18nBundleReady(s.i18n));
    }
    private _subscription: OpController;
    private _usage: OpController;
    private _history: OpController;
    private _refreshTimer: number | undefined;
    private _refreshCount = 0;
    private readonly _planChange: OpController | null;
    private _locale: SelectController<string>;
    private _routerSearch: SelectController<string>;
    private _i18nReady: SelectController<boolean>;


    private _amountLabel(value: unknown): string {
        return formatBillingRub(value, this._locale.value);
    }

    override connectedCallback(): void {
        super.connectedCallback();
        this._subscription.run();
        this._usage.run();
        this._history.run();
        this._refreshCount = 0;
        this.useDomEvent(document, 'visibilitychange', () => this._scheduleRefresh());
    }

    override disconnectedCallback(): void {
        window.clearTimeout(this._refreshTimer);
        this._refreshTimer = undefined;
        super.disconnectedCallback();
    }

    override updated() {
        this._notifyPaymentReturn();
        this._scheduleRefresh();
    }

    private _scheduleRefresh(): void {
        if (!this.isConnected || document.hidden) {
            window.clearTimeout(this._refreshTimer);
            this._refreshTimer = undefined;
            return;
        }
        if (this._refreshTimer !== undefined || this._history.busy || this._refreshCount >= 4) return;
        if (this._historyOffset !== 0) return;
        const recent = historyItems(this._history.lastResult).filter(row =>
            row.payment_provider === 'tinkoff' && typeof row.created_at === 'string'
            && Date.now() - instantMilliseconds(row.created_at) < 30 * 60_000
        );
        const pending = recent.some(row => row.status === 'pending');
        if (!pending && !recent.some(row => row.receipt_status === 'waiting')) return;
        this._refreshTimer = window.setTimeout(() => {
            this._refreshTimer = undefined;
            this._refreshCount++;
            if (this._history.busy || this._historyOffset !== 0) return;
            void this._loadHistory(0, true);
        }, 4_000 * 2 ** this._refreshCount);
    }

    _notifyPaymentReturn() {
        if (!this._i18nReady.value) {
            return;
        }
        const search = this._routerSearch.value;
        if (typeof search !== 'string') {
            throw new Error('router.search must be a string');
        }
        if (search === '') {
            return;
        }
        const params = new URLSearchParams(search.startsWith('?') ? search.slice(1) : search);
        const payment = params.get('payment');
        if (payment === null) {
            return;
        }
        // A return URL can be edited. Only the server ledger can report a financial result.
        if ((payment === 'success' || payment === 'fail') && params.get('transaction_id')?.trim()) {
            this.toast('toast_payment_return', { type: 'info' });
        }
        this.navigate('billing', {}, { replace: true, search: '' });
    }

    _topup() {
        if (canTopup(this._subscription.lastResult)) this.openModal(FrontendTopupModal, topupOptions(this._subscription.lastResult));
    }

    _changePlan(plan: string) {
        this._planChange?.run({ plan });
    }

    _renderSubscription(subscription: unknown) {
        const record = isPlainRecord(subscription) ? subscription : null;
        const plan = record === null ? undefined : record.plan;
        const held = moneyField(record?.router_held);
        const reserved = positiveAmount(held);
        const budget = moneyField(record === null ? undefined : record.monthly_budget);
        const spent = moneyField(record === null ? undefined : record.current_month_spent);
        const periodStart = record === null ? undefined : record.billing_period_start;
        const pct = _percent(spent, budget);
        const planName = typeof plan === 'string' && plan !== '' ? this.t(`tariff_plans.${plan.toLowerCase()}.name`) : '—';
        return html`
            <div class="grid">
                <platform-metric-card .label=${this.t('current_plan.title')} .displayValue=${planName}></platform-metric-card>
                <platform-metric-card .label=${this.t(reserved ? 'current_plan.available' : 'current_plan.balance')}
                    .displayValue=${this._amountLabel(reserved ? record?.available_balance : record?.balance)}>
                    ${reserved ? html`
                        <div class="stat-meta">${this.t('current_plan.balance')} · ${this._amountLabel(record?.balance)}</div>
                        <div class="stat-meta">${this.t('current_plan.router_held')} · ${this._amountLabel(held)}</div>
                    ` : nothing}
                </platform-metric-card>
                <platform-metric-card .label=${this.t('budget_usage.spent_this_month')}
                    .displayValue=${this._amountLabel(spent)}>
                    ${pct !== null
                        ? html`
                            ${renderMeter(this.t('budget_usage.spent_this_month'), pct, pct >= 100 ? 'error' : undefined)}
                            <div class="stat-meta">
                                ${pct}% ${this.t('budget_usage.used')} · ${this.t('current_plan.monthly_limit')}: ${this._amountLabel(budget)}
                            </div>
                        `
                        : html`<div class="stat-meta">${positiveAmount(budget)
                            ? this.t('current_plan.monthly_limit') + ' ' + this._amountLabel(budget)
                            : this.t('current_plan.no_limit')}</div>`
                    }
                </platform-metric-card>
                <platform-metric-card .label=${this.t('budget_usage.billing_period')}
                    .displayValue=${formatPlatformDate(periodStart, this._locale.value)}></platform-metric-card>
            </div>

            ${renderSandboxTime(this, record?.sandbox)}
            ${record?.can_change_plan === true ? this._renderPlans(plan) : nothing}
        `;
    }

    private _renderPrices() {
        return html`
            <section>
                <h3>${this.t('price.title')}</h3>
                <div class="stat-meta">${this.t('price.description')}</div>
                <div class="price-grid">
                    ${['room', 'recording', 'capture', 'stt', 'tts', 'vad', 'model', 'embedding', 'rerank',
                        'search', 'sandbox'].map(action => html`<platform-price-chip detailed .action=${action}></platform-price-chip>`)}
                </div>
            </section>
        `;
    }

    private _renderPlans(plan: unknown) {
        if (!this._planChange) return nothing;
        const busy = this._planChange.busy;
        const current = typeof plan === 'string' ? plan.toLowerCase() : '';
        return html`
            <div class="plan-row">
                ${PLAN_KEYS.map(p => html`
                    <button class="btn btn-ghost"
                        aria-current=${current === p ? 'true' : 'false'}
                        ?disabled=${current === p || busy}
                        @click=${() => this._changePlan(p)}
                    >${this.t(`tariff_plans.${p}.name`)}</button>
                `)}
            </div>
        `;
    }

    _renderUsage(usage: unknown) {
        if (!isPlainRecord(usage)) return '';
        const resourceRows = usageRows(usage.by_resource);
        const userRows = usageRows(usage.by_user);
        return html`
            <section>
                <h3>${this.t('usage_stats.title')}</h3>
                <div class="grid">
                    <platform-metric-card .label=${this.t('usage_stats.total_cost')}
                        .displayValue=${this._amountLabel(usage.total_cost)}></platform-metric-card>
                    <platform-metric-card .label=${this.t('usage_stats.total_calls')}
                        .displayValue=${String(shownCount(usage.total_calls))}></platform-metric-card>
                </div>
            </section>

            <section>
                <h3>${this.t('resources.title')}</h3>
                ${resourceRows.length === 0
                    ? html`<platform-empty-state icon="database" title=${this.t('resources.no_data')}></platform-empty-state>`
                    : html`
                        <div class="records-table-scroll"><table class="records-table">
                            <thead><tr>
                                <th>${this.t('resources.resource')}</th>
                                <th class="num">${this.t('resources.calls')}</th>
                                <th class="num">${this.t('resources.cost')}</th>
                            </tr></thead>
                            <tbody>
                                ${resourceRows.map(([resource, info]) => html`
                                    <tr>
                                        <td data-label=${this.t('resources.resource')}>${resource === 'sandbox:millisecond' ? this.t('sandbox_time.resource', null, 'platform') : resource}</td>
                                        <td class="num" data-label=${this.t('resources.calls')}>${shownCount(info.calls)}</td>
                                        <td class="num" data-label=${this.t('resources.cost')}>${this._amountLabel(info.cost)}</td>
                                    </tr>
                                `)}
                            </tbody>
                        </table></div>
                    `
                }
            </section>

            <section>
                <h3>${this.t('users.title')}</h3>
                ${userRows.length === 0
                    ? html`<platform-empty-state icon="users" title=${this.t('users.no_data')}></platform-empty-state>`
                    : html`
                        <div class="records-table-scroll"><table class="records-table">
                            <thead><tr>
                                <th>${this.t('users.user')}</th>
                                <th class="num">${this.t('users.calls')}</th>
                                <th class="num">${this.t('users.cost')}</th>
                            </tr></thead>
                            <tbody>
                                ${userRows.map(([user, info]) => html`
                                    <tr>
                                        <td data-label=${this.t('users.user')}><platform-user-chip user-id=${user}></platform-user-chip></td>
                                        <td class="num" data-label=${this.t('users.calls')}>${shownCount(info.calls)}</td>
                                        <td class="num" data-label=${this.t('users.cost')}>${this._amountLabel(info.cost)}</td>
                                    </tr>
                                `)}
                            </tbody>
                        </table></div>
                    `
                }
            </section>
        `;
    }

    _historyProviderLabel(p: Record<string, unknown>) {
        const key = p.payment_provider;
        if (typeof key !== 'string' || key === '') {
            throw new Error('payment_provider is required');
        }
        if (key === 'invoice') return this.t('history_table.provider_invoice');
        if (key === 'tinkoff') {
            return this.t('history_table.provider_tinkoff');
        }
        if (key === 'grant') {
            return this.t('history_table.provider_grant');
        }
        if (key === 'yoomoney') {
            return this.t('history_table.provider_yoomoney');
        }
        throw new Error(`unknown payment_provider: ${key}`);
    }

    _historyNote(p: Record<string, unknown>) {
        const m = p.metadata;
        if (!isPlainRecord(m)) {
            return '';
        }
        const n = m.note;
        if (typeof n !== 'string' || n === '') {
            return '';
        }
        return n;
    }

    private _receiptSupport() {
        return renderSupportLink(this.t('history_table.receipt_support'), {
            className: 'receipt-link', topic: 'topup', personal: true,
        });
    }

    private _receiptCell(row: Record<string, unknown>, note: string) {
        if (row.payment_provider === 'invoice') return html`<code class="invoice-id">${row.transaction_id}</code>`;
        if (!row.receipt_status) return note || '—';
        const links = Array.isArray(row.receipts) ? row.receipts.filter(isPlainRecord) : [];
        const failed = row.receipt_status === 'error';
        const refund = row.status === 'refunded' && !links.some(link => link.refund);
        const message = refund
            ? (failed ? this.t('history_table.refund_error') : this.t('history_table.refund_waiting'))
            : (failed ? this.t('history_table.receipt_error') : this.t('history_table.receipt_waiting'));
        const notice = row.receipt_status === 'ready' ? nothing : html`
            <span class="receipt-message" role="status">${message}</span>
            ${failed ? this._receiptSupport() : nothing}`;
        const documents = links.length === 0 ? nothing : html`<div class="receipt-links">${links.map(link => {
            if (typeof link.url !== 'string' || !link.url.startsWith('https://')) return nothing;
            const sameKind = links.filter(other => other.refund === link.refund);
            const label = link.refund ? this.t('history_table.refund_receipt') : this.t('history_table.open_receipt');
            return html`<a class="receipt-link" href=${link.url} target="_blank" rel="noopener noreferrer"
                aria-describedby="receipt-hint">
                ${label}${sameKind.length > 1 ? ` · ${sameKind.indexOf(link) + 1}` : nothing}
                <platform-icon name="external-link" size="16" aria-hidden="true"></platform-icon>
            </a>`;
        })}</div>`;
        return html`<div class="receipt-documents">${documents}${notice}</div>`;
    }

    private get _historyOffset(): number {
        const page = this._history.lastResult;
        return isPlainRecord(page) && typeof page.offset === 'number' ? page.offset : 0;
    }

    private async _loadHistory(offset: number, automatic = false): Promise<void> {
        if (this._history.busy) return;
        if (!automatic) this._refreshCount = 0;
        // The balance read must start after the history read. Otherwise it can
        // finish with the pre-refund amount while the row already shows Refunded.
        const result = await this._history.run({ offset });
        if (this.isConnected && result) await this._subscription.run();
    }

    _renderHistory(history: Record<string, unknown>[]) {
        const page = this._history.lastResult;
        const offset = this._historyOffset;
        const limit = isPlainRecord(page) && typeof page.limit === 'number' ? page.limit : 0;
        const total = isPlainRecord(page) && typeof page.total === 'number' ? page.total : 0;
        const busy = this._history.busy;
        return html`
            <section class="history" aria-busy=${busy ? 'true' : 'false'}>
                <div class="history-bar">
                    <h3>${this.t('payment_history.title')}</h3>
                        <button class="btn btn-ghost icon-only history-refresh" ?disabled=${busy || this._subscription.busy}
                            aria-label=${this.t('payment_history.refresh')} title=${this.t('payment_history.refresh')}
                            @click=${() => this._loadHistory(offset)}>
                            <platform-icon name="refresh" size="18" aria-hidden="true"></platform-icon>
                        </button>
                    ${limit && (offset > 0 || total > limit) ? html`
                        <div class="history-controls">
                            <button class="btn btn-ghost" ?disabled=${busy || !offset}
                                @click=${() => this._loadHistory(Math.max(0, offset - limit))}>
                                ${this.t('payment_history.newer')}
                            </button>
                            <button class="btn btn-ghost" ?disabled=${busy || offset + limit >= total}
                                @click=${() => this._loadHistory(offset + limit)}>
                                ${this.t('payment_history.older')}
                            </button>
                        </div>` : nothing}
                </div>
                ${this._history.error ? html`<p role="alert">${this.t('payment_history.error')}</p>` : nothing}
                ${history.some(p => Array.isArray(p.receipts) && p.receipts.length) ? html`
                    <div class="receipt-hint">
                        <span id="receipt-hint">${this.t('history_table.print_hint')}</span>
                        ${history.some(p => p.receipt_status === 'error') ? nothing : this._receiptSupport()}
                    </div>
                ` : nothing}
                ${history.length ? this._historyTable(history) : this._history.error ? nothing
                    : busy ? html`<p role="status">${this.t('payment_history.loading')}</p>`
                    : html`<platform-empty-state
                        icon="list-check"
                        title=${this.t('payment_history.empty_title')}
                        hint=${this.t('payment_history.empty_description')}
                    ></platform-empty-state>`}
            </section>
        `;
    }

    private _historyTable(history: Record<string, unknown>[]) {
        return html`
                <div class="records-table-scroll"><table class="records-table">
                    <thead><tr>
                        <th>${this.t('history_table.date')}</th>
                        <th class="num">${this.t('history_table.amount')}</th>
                        <th>${this.t('history_table.provider')}</th>
                        <th>${this.t('history_table.comment')}</th>
                        <th>${this.t('history_table.status')}</th>
                    </tr></thead>
                    <tbody>
                        ${history.map((p) => {
                            const st = p.status;
                            const status = typeof st === 'string' && st !== '' ? st.toLowerCase() : 'error';
                            const statusLabel = this.t(`status.${status}`);
                            const note = this._historyNote(p);
                            return html`
                                <tr>
                                    <td data-label=${this.t('history_table.date')}>${formatPlatformDateTime(p.created_at, this._locale.value)}</td>
                                    <td class="num" data-label=${this.t('history_table.amount')}>${this._amountLabel(p.amount)}</td>
                                    <td data-label=${this.t('history_table.provider')}>${p.payment_provider === 'invoice' && typeof p.transaction_id === 'string'
                                        ? html`<a download href=${invoiceDownloadUrl(p.transaction_id)}>${this._historyProviderLabel(p)}</a>`
                                        : this._historyProviderLabel(p)}</td>
                                    <td data-label=${p.receipt_status ? this.t('history_table.fiscal') : this.t('history_table.comment')}>
                                        ${this._receiptCell(p, note)}
                                    </td>
                                    <td data-label=${this.t('history_table.status')}><span class="status-tag ${status}">${statusLabel}</span></td>
                                </tr>
                            `;
                        })}
                    </tbody>
                </table></div>
        `;
    }

    override render(): TemplateResult {
        const subscription = this._subscription.lastResult;
        const usage = this._usage.lastResult;
        const historyResult = this._history.lastResult;
        const history = historyItems(historyResult);
        const loading = this._subscription.busy && !subscription;
        return html`
            <page-header
                title=${this.t('frontend_console.page_title')}
                subtitle=${this.t('frontend_console.summary')}
            >
                ${!canTopup(subscription) ? nothing : html`<platform-button slot="actions" variant="primary" @click=${this._topup}>
                    ${this.t('frontend_console.top_up')}
                </platform-button>`}
            </page-header>
            ${loading
                ? html`<platform-empty-state loading></platform-empty-state>`
                : html`
                    ${this._renderSubscription(subscription)}
                    ${this._renderHistory(history)}
                    ${this._renderPrices()}
                    ${this._renderUsage(usage)}
                `
            }
        `;
    }
}

customElements.define('frontend-billing-page', FrontendBillingPage);
