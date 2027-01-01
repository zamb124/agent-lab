import { statusDot } from '@platform/lib/styles/shared/badge.styles.js';
import '@platform/lib/components/fields/platform-field.js';
import { css, html, nothing } from 'lit';
import type { CSSResultGroup, PropertyValues } from 'lit';
import { platformConfirm } from '@platform/lib/components/platform-confirm-modal.js';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import { formatPlatformDateTime } from '@platform/lib/utils/format-platform-date.js';
import { formatPlatformCurrencyRub } from '@platform/lib/utils/format-platform-number.js';
import type { BankReceipt, LedgerEntry, LedgerPage } from '@platform/lib/events/wire/frontend.gen.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import { invoiceDownloadUrl, transferConfirmationUrl } from '../../app/billing-access.js';

const providers = ['invoice', 'tinkoff', 'grant', 'yoomoney'] as const;
const statuses = ['success', 'pending', 'review', 'failed', 'cancelled', 'refunded'] as const;

function entry(value: unknown): value is LedgerEntry {
    return isPlainRecord(value) && typeof value.transaction_id === 'string'
        && typeof value.company_name === 'string' && typeof value.company_id === 'string'
        && typeof value.amount === 'number' && typeof value.created_at === 'string'
        && (value.completed_at === null || typeof value.completed_at === 'string')
        && (value.operation === null || typeof value.operation === 'string')
        && statuses.some(s => s === value.status) && providers.some(p => p === value.provider);
}

const pageSize = 25;

export class FrontendPaymentLedger extends PlatformElement {
    static i18nNamespace = 'frontend';
    static override properties = { companyId: { type: String } };
    declare companyId: string;
    static override styles: CSSResultGroup = [PlatformElement.styles, css`
        :host { display:block; min-width:0; container-type:inline-size; color:var(--text-primary) }
        .heading, .actions, .filters, .pages, .row {display:flex; align-items:center; gap:var(--space-3); flex-wrap:wrap}
        h2 {margin:0; font-size:var(--text-lg)}
        .heading,.pages {justify-content:space-between}
        .filters {margin:var(--space-4) 0}
        .filters {display:grid; grid-template-columns: minmax(12rem, 2fr) minmax(9rem, 1fr) minmax(9rem, 1fr) auto; align-items:end}
        platform-field {min-width:0}
        button:focus-visible,a:focus-visible {outline:2px solid var(--accent);outline-offset:2px}
        article {padding:var(--space-4) 0;border-top:1px solid var(--border-default)}
        .row {display:grid;grid-template-columns:minmax(0,1.55fr) minmax(0,1.36fr) minmax(0,.8fr) minmax(0,1fr)}
        .cell {display:grid;align-content:center;gap:.3rem;min-width:0;overflow-wrap:anywhere}
        small, time, code {font-size:var(--text-xs); color:var(--text-secondary)}
        code {word-break:break-all;user-select:all; font-family:var(--font-mono)}
        strong {font-variant-numeric:tabular-nums}
        .amount {font-size:var(--text-base)}
        .state {display:inline-flex;align-items:center;gap:.4rem;font-size:var(--text-sm)}
        .state:before { ${statusDot} content: ''; background: currentColor; }
        .success:before {background:var(--success)}
        .pending:before,.review:before {background:var(--warning)}
        .failed:before {background:var(--error)}
        a {color:var(--accent);font-weight:550;text-decoration:underline;text-underline-offset:3px}
        .actions {justify-content:flex-end; gap:.6rem; font-size:var(--text-sm)}
        .match .actions {justify-content:flex-start}
        .match, .match .actions {scroll-margin-block:var(--space-4) 6rem}
        .match {display:grid;gap:var(--space-4);padding:var(--space-4);margin-top:var(--space-3);
            border-radius:var(--radius-lg); background:color-mix(in srgb,var(--accent) 6%,transparent)}
        .fields {display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:var(--space-3)}
        .feedback {margin:var(--space-4) 0}
        [role=alert] {color:var(--error)}
        @container (max-width: 980px) {
            .row {grid-template-columns:minmax(0,1fr) minmax(0,1fr)}
            .actions {justify-content:flex-start}
        }
        @container (max-width: 860px) {
            .fields,.filters {grid-template-columns:minmax(0,1fr) minmax(0,1fr)}
        }
        @container (max-width: 520px) {
            .row,.filters,.fields {display:grid;grid-template-columns:minmax(0,1fr)}
            .cell {gap:.2rem}
            .actions {justify-content:space-between}
            .actions a {display:inline-flex;align-items:center;min-height:44px}
            .actions .btn {min-height:44px}
            article:has(.match) {padding-bottom:6rem}
            .match {padding:var(--space-3)}
            .match .actions {display:grid;grid-template-columns:1fr}
            .match .actions button[type=submit] {grid-row:1}
            .filters {gap:var(--space-2)}
        }
    `];
    private readonly searchOp = this.useOp('frontend/admin_billing_transactions');
    private readonly reconcileOp = this.useOp('frontend/admin_billing_reconcile');
    private rows: LedgerEntry[] = [];
    private total = 0;
    private offset = 0;
    private filters: LedgerPage = {};
    private editing = '';
    private reference = '';
    private provider = '';
    private statusFilter = '';
    private statement = '';
    private operation = '';
    private payer = '';
    private amountInput: number | null = null;
    private confirmed = false;
    private loading = false;
    private posting = false;
    private failure = '';
    private done = '';
    private version = 0;

    override connectedCallback() {
        super.connectedCallback();
        if (this.hasUpdated) void this.reload(0);
    }

    override willUpdate(changed: PropertyValues<this>) {
        super.willUpdate(changed);
        if (!this.hasUpdated || changed.has('companyId')) {
            this.done = '';
            this.total = 0;
            this.rows = [];
            void this.reload(0);
        }
    }

    async canLeave() {
        if (this.posting) return false;
        if (!this.editing) return true;
        return await platformConfirm(this.label('discard_match'), {
            confirmText: this.label('close_match'), cancelText: this.label('keep_match'),
        }) === true;
    }

    override disconnectedCallback() {
        this.version++;
        this.rows = [];
        this.editing = '';
        super.disconnectedCallback();
    }

    private label(key: string) { return this.t('ledger.' + key); }

    private async reload(offset: number) {
        const version = ++this.version;
        this.editing = '';
        this.loading = true;
        this.failure = '';
        this.requestUpdate();
        try {
            const response = await this.searchOp.run({ ...this.filters, company_id: this.companyId || undefined, offset, limit: pageSize });
            if (!isPlainRecord(response) || !Array.isArray(response.items) || !response.items.every(entry)
                || typeof response.total !== 'number') throw new Error('Invalid ledger');
            if (version !== this.version) return;
            this.offset = offset;
            if (this.companyId && response.items.some(row => row.company_id !== this.companyId)) {
                throw new Error('Ledger company mismatch');
            }
            this.rows = response.items;
            this.total = response.total;
        } catch {
            if (version !== this.version) return;
            this.rows = [];
            this.total = 0;
            this.failure = 'error';
        } finally {
            if (version === this.version) {
                this.loading = false;
                this.requestUpdate();
            }
        }
    }

    private async filter(event: SubmitEvent) {
        event.preventDefault();
        if (!(event.target instanceof HTMLFormElement) || !(await this.canLeave())) return;
        this.filters = {
            reference: this.reference.trim(),
            provider: providers.find(p => p === this.provider),
            status: statuses.find(s => s === this.statusFilter),
        };
        this.done = '';
        void this.reload(0);
    }

    private edited() {
        this.confirmed = false;
        this.failure = '';
        this.requestUpdate();
    }

    private mismatch(entry: LedgerEntry) {
        if (this.amountInput !== null && this.amountInput !== entry.amount) return 'wrong_amount';
        if (this.statement.trim() && !this.statement.toUpperCase().includes(entry.transaction_id)) return 'wrong_reference';
        if (this.operation.trim() && !/^[A-Za-z0-9][A-Za-z0-9._:/-]{2,99}$/.test(this.operation.trim())) return 'wrong_operation';
        if (this.payer.trim() && !/^[0-9]{10}([0-9]{2})?$/.test(this.payer.trim())) return 'wrong_inn';
        return '';
    }

    private canPost(entry: LedgerEntry) {
        return !this.posting && this.confirmed && this.amountInput !== null && !!this.operation.trim()
            && !!this.payer.trim() && !!this.statement.trim() && !this.mismatch(entry);
    }

    private async settle(event: SubmitEvent, entry: LedgerEntry) {
        event.preventDefault();
        if (this.posting || this.editing !== entry.transaction_id || !(event.target instanceof HTMLFormElement)) return;
        if (!this.canPost(entry) || !this.amountInput || (this.companyId && this.companyId !== entry.company_id)) return;
        this.posting = true;
        this.failure = '';
        this.requestUpdate();
        try {
            const request: BankReceipt = {
                number: entry.transaction_id, reference: this.statement.trim(), payer_inn: this.payer.trim(),
                operation: this.operation.trim(), confirmed: this.confirmed, amount: this.amountInput,
            };
            const response = await this.reconcileOp.run(request);
            if (!isPlainRecord(response) || typeof response.applied !== 'boolean') throw new Error('Invalid posting');
            if (!this.isConnected) return;
            this.done = response.applied ? 'done' : 'recorded';
            await this.reload(this.offset);
        } catch {
            const code = this.reconcileOp.failureCode;
            this.confirmed = false;
            this.failure = code && ['invoice_mismatch', 'invoice_claimed', 'invoice_closed'].includes(code)
                ? this.t('errors.' + code, null, 'platform') : this.label('uncertain');
        } finally {
            this.posting = false;
            this.requestUpdate();
            await this.updateComplete;
            if (this.isConnected) this.renderRoot.querySelector(this.editing ? '.match .actions' : '.feedback')
                ?.scrollIntoView({block: 'nearest'});
        }
    }

    private match(entry: LedgerEntry) {
        const problem = this.mismatch(entry);
        return html`<form class="match" @submit=${(event: SubmitEvent) => this.settle(event, entry)}>
            <platform-field type="string" mode="edit" required maxlength="512" ?disabled=${this.posting}
                .label=${this.label('statement')} .value=${this.statement}
                @change=${(e: CustomEvent<{value:string}>) => { this.statement=e.detail.value; this.edited(); }}></platform-field>
            <div class="fields">
                <platform-field type="string" mode="edit" ?disabled=${this.posting} required maxlength="100" .label=${this.label('operation')}
                    .value=${this.operation} @change=${(e: CustomEvent<{value:string}>) => { this.operation=e.detail.value; this.edited(); }}></platform-field>
                <platform-field type="string" mode="edit" ?disabled=${this.posting} required inputmode="numeric" maxlength="12" .label=${this.label('payer')}
                    .value=${this.payer} @change=${(e: CustomEvent<{value:string}>) => { this.payer=e.detail.value; this.edited(); }}></platform-field>
                <platform-field type="number" mode="edit" ?disabled=${this.posting} required .label=${this.label('amount')}
                    .value=${this.amountInput} @change=${(e: CustomEvent<{value:number|null}>) => { this.amountInput=e.detail.value; this.edited(); }}></platform-field>
            </div>
            ${problem ? html`<div role="alert">${this.label(problem)}</div>` : nothing}
            <platform-field type="boolean" mode="edit" ?disabled=${this.posting} .label=${this.label('confirm')}
                .value=${this.confirmed} @change=${(e: CustomEvent<{value:boolean}>) => { this.confirmed=e.detail.value; this.requestUpdate(); }}></platform-field>
            ${this.failure ? html`<div role="alert">${this.failure}</div>` : nothing}
            <div class="actions">
                <button class="btn btn-ghost" type="button" ?disabled=${this.posting}
                    @click=${() => { this.editing = ''; this.failure = ''; this.requestUpdate(); }}>${this.label('cancel')}</button>
                <button class="btn btn-primary" type="submit" ?disabled=${!this.canPost(entry)}>${this.label('credit')} ${this.amount(entry)}</button>
            </div>
        </form>`;
    }

    private async openMatch(entry: LedgerEntry) {
        this.editing = entry.transaction_id;
        this.failure = '';
        this.statement = this.filters.reference?.toUpperCase().includes(entry.transaction_id) ? this.filters.reference : '';
        this.operation = '';
        this.payer = '';
        this.amountInput = null;
        this.confirmed = false;
        this.done = '';
        this.requestUpdate();
        await this.updateComplete;
        this.renderRoot.querySelector('.match')?.scrollIntoView({block: 'nearest'});
    }

    private amount(entry: LedgerEntry) {
        return formatPlatformCurrencyRub(entry.amount, this.platformLocale, {minimumFractionDigits: 2, maximumFractionDigits: 2});
    }

    private row(entry: LedgerEntry) {
        const invoice = entry.provider === 'invoice';
        const opened = this.editing === entry.transaction_id;
        return html`<article>
            <div class="row">
                <div class="cell">
                    <strong>${entry.company_name}</strong>
                    <code>ID · ${entry.company_id}</code>
                    <time datetime=${entry.created_at}>${formatPlatformDateTime(entry.created_at, this.platformLocale)}</time>
                    <small>${this.label(entry.provider)}</small>
                </div>
                <div class="cell">
                    <code>${entry.transaction_id}</code>
                    ${entry.operation ? html`<small>${this.label('bank')} · ${entry.operation}</small>` : nothing}
                </div>
                <div class="cell">
                    <strong class="amount">${this.amount(entry)}</strong>
                    <span class=${'state ' + entry.status}>${this.label(entry.status)}</span>
                    ${entry.completed_at ? html`<time datetime=${entry.completed_at}>${formatPlatformDateTime(entry.completed_at, this.platformLocale)}</time>` : nothing}
                </div>
                <div class="actions">
                    ${invoice ? html`<a download href=${invoiceDownloadUrl(entry.transaction_id)}>${this.label('pdf')}</a>` : nothing}
                    ${invoice && entry.status === 'success' ? html`<a download href=${transferConfirmationUrl(entry.transaction_id)}
                        title=${this.label('confirmation_hint')}>${this.label('confirmation')}</a>` : nothing}
                    ${invoice && entry.status === 'pending' && !opened ? html`<button class="btn btn-secondary" type="button"
                        ?disabled=${this.posting || !!this.editing} @click=${() => this.openMatch(entry)}>${this.label('show')}</button>` : nothing}
                </div>
            </div>
            ${opened ? this.match(entry) : nothing}
        </article>`;
    }

    private selector(title: string, value: string, options: readonly string[], all: string, change: (key:string)=>void) {
        return html`<platform-field type="enum" mode="edit" .label=${this.label(title)} .value=${value || all}
            .config=${{allowBlank: false, values: [all,...options].map(key => ({value:key, label:this.label(key)}))}}
            ?disabled=${this.loading || this.posting || !!this.editing} @change=${(e:CustomEvent<{value:string}>) => {
                change(e.detail.value === all ? '' : e.detail.value);
                this.requestUpdate();
            }}></platform-field>`;
    }

    override render() {
        const busy = this.posting || this.loading || !!this.editing;
        return html`<div class="heading">
                <h2>${this.label(this.companyId ? 'selected_title' : 'title')}</h2>
                <small>${this.label('total')} · ${this.total}</small>
            </div>
            <form class="filters" @submit=${this.filter}>
                <platform-field type="string" maxlength="512" input-type="search" mode="edit" .label=${this.label('search')}
                    .value=${this.reference} ?disabled=${busy} @change=${(e:CustomEvent<{value:string}>) => {this.reference=e.detail.value;}}></platform-field>
                ${this.selector('method', this.provider, providers, 'all', value => {this.provider=value;})}
                ${this.selector('status', this.statusFilter, statuses, 'states', value => {this.statusFilter=value;})}
                <button class="btn btn-primary" type="submit" ?disabled=${busy}>${this.label('find')}</button>
            </form>
            ${this.done ? html`<div role="status" class="feedback">${this.label(this.done)}</div>` : nothing}
            ${this.loading ? html`<p role="status">${this.label('loading')}</p>`
                : this.failure === 'error' ? html`<p role="alert">${this.label('error')}</p>`
                : this.rows.length ? this.rows.map(row => this.row(row)) : html`<p role="status">${this.label('empty')}</p>`}
            ${this.total > pageSize || this.offset ? html`<nav class="pages">
                <button class="btn btn-secondary" ?disabled=${busy || !this.offset}
                    @click=${() => this.reload(this.offset - pageSize)}>${this.label('previous')}</button>
                <small>${this.offset + 1} – ${this.offset + this.rows.length} / ${this.total}</small>
                <button class="btn btn-secondary" ?disabled=${busy || this.offset + pageSize >= this.total}
                    @click=${() => this.reload(this.offset + pageSize)}>${this.label('next')}</button>
            </nav>` : nothing}`;
    }
}

customElements.define('frontend-payment-ledger', FrontendPaymentLedger);
