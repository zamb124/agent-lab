import { css, html, nothing } from 'lit';
import type { CSSResultGroup, TemplateResult } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import { formatPlatformDate, formatPlatformDateTime } from '@platform/lib/utils/format-platform-date.js';
import { formatPlatformNumber } from '@platform/lib/utils/format-platform-number.js';
import type { BalanceAmount, ProviderBalance } from '@platform/lib/events/wire/frontend.gen.js';
import '@platform/lib/components/platform-button.js';

export class ProviderBalancesPanel extends PlatformElement {
    static i18nNamespace = 'frontend';
    static override styles: CSSResultGroup = [PlatformElement.styles, css`
        :host {
            display: block;
            container-type: inline-size;
            color: var(--text-primary);
            font-size: var(--text-sm);
            font-variant-numeric: tabular-nums;
            overflow-wrap: anywhere;
        }
        h2, h3, ul, p { margin: 0; }
        h2 { font-size: var(--text-xl); letter-spacing: -.025em; }
        h3 { font-size: var(--text-base); }
        header, .heading, .summary, .state {
            display: flex;
            align-items: center;
            gap: var(--space-2);
        }
        header, .heading { justify-content: space-between; flex-wrap: wrap; }
        header { padding-block: var(--space-2) var(--space-4); }
        p, small, time, .state, .heading span { color: var(--text-secondary); }
        p { margin-top: var(--space-1); line-height: 1.5; }
        .summary {
            padding: var(--space-3) var(--space-4);
            background: var(--glass-solid-subtle);
            border: 1px solid var(--glass-border-subtle);
            border-radius: var(--radius-lg);
            flex-wrap: wrap;
            column-gap: var(--space-5);
        }
        .summary span { display: flex; gap: var(--space-2); align-items: baseline; }
        .summary b { font-size: var(--text-lg); }
        .summary .attention { color: var(--warning); }
        .heading { margin: var(--space-5) 0 var(--space-2); }
        ul { list-style: none; padding: 0; border: 1px solid var(--glass-border-subtle); border-radius: var(--radius-lg); }
        li {
            display: grid;
            grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) minmax(0, 1.25fr) minmax(0, 1fr);
            gap: var(--space-2) var(--space-4);
            align-items: center;
            padding: var(--space-3) var(--space-4);
        }
        li + li { border-top: 1px solid var(--glass-border-subtle); }
        strong { font-weight: var(--font-medium); }
        .amount { text-align: end; font-size: var(--text-lg); }
        .amount small { font-size: var(--text-xs); font-weight: var(--font-medium); }
        .state::before {
            content: '';
            inline-size: var(--space-2);
            block-size: var(--space-2);
            flex: none;
            border-radius: var(--radius-full);
            background: var(--text-tertiary);
        }
        [data-tone=ok] .state::before { background: var(--success); }
        [data-tone=warning] .state::before { background: var(--warning); }
        [data-tone=empty] .state::before { background: var(--error); }
        [data-tone=empty] b, [role=alert] { color: var(--error); }
        [data-tone=warning] b { color: var(--text-secondary); }
        time { font-size: var(--text-xs); text-align: end; }
        .notice { padding: var(--space-4); background: var(--glass-solid-subtle); border-radius: var(--radius-lg); }
        .motion-skeleton { height: var(--control-height); margin-bottom: var(--space-2); }
        @container (max-width: 760px) {
            li { grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); padding: var(--space-3); }
            .amount { grid-area: 1 / 2; font-size: var(--text-base); }
            .state { font-size: var(--text-xs); }
            time { grid-column: 2; }
            .state:last-child { grid-column: 1 / -1; }
            time span { display: block; }
        }
        @container (max-width: 580px) {
            .summary {
                display: grid;
                grid-template-columns: repeat(3, minmax(0, 1fr));
                align-items: start;
                padding-inline: var(--space-2);
                gap: var(--space-1);
                font-size: var(--text-xs);
                color: var(--text-secondary);
            }
            .summary span {
                flex-direction: column;
                align-items: center;
                text-align: center;
                text-wrap: balance;
                gap: var(--space-1);
            }
            .summary b { color: var(--text-primary); }
            .summary span + span { border-inline-start: 1px solid var(--glass-border-subtle); }
            header { gap: var(--space-3); }
            platform-button { width: 100%; --platform-command-width: 100%; }
        }
    `];

    private readonly _load = this.useOp('frontend/provider_balances_load');
    private readonly _company = this.select(state => state.auth.user?.company_id);

    private _owner: string | null = null;

    override connectedCallback() {
        super.connectedCallback();
        this._owner = this._company.value ?? null;
        const reload = () => {
            if (!document.hidden && this._owner && this._company.value === this._owner) void this._load.run();
        };
        this.useDomEvent(document, 'visibilitychange', reload);
        reload();
    }

    override disconnectedCallback() {
        this._load.close(null);
        super.disconnectedCallback();
    }

    private _label(key: string) {
        return this.t('settings_page.balances.' + key);
    }

    private _amount(balance: BalanceAmount) {
        const { amount, unit } = balance;
        const credits = unit === 'credits' || unit === 'plan_credits' || unit === 'caps';
        const numeric = formatPlatformNumber(Number(amount), this.platformLocale, {
            minimumFractionDigits: credits ? 0 : 2, maximumFractionDigits: 18,
        });
        return html`${balance.estimated ? html`<span title=${this._label('estimated')}>≈ </span>` : nothing}${numeric} <small>${credits ? this._label(unit) : unit}</small>`;
    }

    private _row(row: ProviderBalance) {
        const { status, balance, measured_at, checked_at } = row;
        const empty = status === 'ok' && balance && Number(balance.amount) <= 0;
        const neutral = status === 'not_configured' || status === 'unsupported' || status === 'pending';
        const tone = empty ? 'empty' : neutral ? 'neutral' : status === 'ok' ? 'ok' : 'warning';
        const when = measured_at ?? checked_at;
        return html`<li data-tone=${tone}>
            <strong>${row.label}${row.capability
                ? html`<br><small>${this.t('settings_page.ai_providers.cap_' + row.capability)}</small>` : nothing}
                ${balance?.period_budget ? html`<br><small>${this._label('api_budget')}</small>` : nothing}</strong>
            <b class="amount">${balance ? this._amount(balance) : '—'}</b>
            <span class="state">${this._label(empty ? Number(balance.amount) < 0 ? 'negative' : 'empty' : status)}</span>
            ${when ? html`<time datetime=${when} title=${formatPlatformDateTime(when, this.platformLocale)}>
                <span>${this._label(measured_at && status !== 'ok' ? 'previous' : 'checked')}</span>
                ${formatPlatformDate(when, this.platformLocale, {
                    day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit',
                })}</time>` : nothing}
        </li>`;
    }

    private _section(title: string, rows: ProviderBalance[]) {
        if (!rows.length) return nothing;
        return html`<section>
            <div class="heading"><h3>${this._label(title)}</h3><span>${rows.length}</span></div>
            <ul>${rows.map(row => this._row(row))}</ul>
        </section>`;
    }

    private _overview(items: ProviderBalance[]) {
        const active: ProviderBalance[] = [];
        const inactive: ProviderBalance[] = [];
        for (const row of items) {
            if (row.status === 'unsupported' || row.status === 'not_configured') inactive.push(row);
            else active.push(row);
        }
        const fresh = active.filter(row => row.status === 'ok');
        const attention = active.filter(row => row.status !== 'pending'
            && (row.status !== 'ok' || (row.balance && Number(row.balance.amount) <= 0)));
        return html`
            <div class="summary" role="status">
                <span><b>${items.length}</b>${this._label('total')}</span>
                <span><b>${fresh.length}</b>${this._label('current')}</span>
                <span><b class=${attention.length ? 'attention' : ''}>${attention.length}</b>${this._label('attention')}</span>
            </div>
            ${this._section('ai', active.filter(row => row.group === 'ai'))}
            ${this._section('search', active.filter(row => row.group === 'search'))}
            ${this._section('inactive', inactive)}
        `;
    }

    override render(): TemplateResult {
        const snapshot = this._load.lastResult;
        if (!this._owner || this._company.value !== this._owner) return html``;
        return html`
            <header>
                <div><h2>${this._label('title')}</h2><p>${this._label(this._owner === 'system' ? 'subtitle' : 'byok')}</p></div>
                <platform-button variant="secondary" icon="refresh" aria-label=${this._label('refresh')} .loading=${this._load.busy}
                    @click=${() => this._load.run()}></platform-button>
            </header>
            ${this._load.error ? html`<p class="notice" role="alert">${this._label('failed')}</p>`
                : snapshot ? html`
                    ${snapshot.checking ? html`<p class="notice" role="status">${this._label('checking')}</p>` : nothing}
                    ${snapshot.items.length ? this._overview(snapshot.items) : snapshot.checking ? nothing
                        : html`<p class="notice" role="status">${this._label('no_keys')}</p>`}`
                : html`<div aria-busy="true">${Array.from({ length: 6 }, () => html`<div class="motion-skeleton"></div>`)}</div>`}
        `;
    }
}

customElements.define('provider-balances', ProviderBalancesPanel);
