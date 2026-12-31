import { css, html, nothing, type ReactiveControllerHost } from 'lit';
import { conversionTerms, formatBillingRub, PRICE_REFRESH_MS, type ModelPrices } from '../../utils/company-prices.js';
import { flowUIText } from '../../flow-ui/utils/text.js';
import type { ChatPreference } from './llm-selection.js';
import { stepRoute } from './model-choice.js';
import { modelPayment, type ModelPickerItem } from './model-registry.js';

export interface ModelPriceReader {
    readonly canSelectChatModel: boolean;
    modelPrices(companyId: string, userId: string, signal: AbortSignal): Promise<ModelPrices>;
}

/** Price reads are independent of selection, never keep an old company's tariff during a refresh. */
export class ModelPricePreview {
    private _prices: ModelPrices | 'loading' | 'unavailable' | null = null;
    private _read: AbortController | undefined;
    private _nextRead: number | undefined;

    constructor(private readonly host: ReactiveControllerHost) {}

    clear() {
        this._read?.abort();
        this._read = undefined;
        window.clearTimeout(this._nextRead);
        this._prices = null;
    }

    load(client: ModelPriceReader | null, companyId: string, userId: string) {
        this.clear();
        if (!client?.canSelectChatModel || !companyId || !userId) return;
        const read = new AbortController();
        this._read = read;
        this._prices = 'loading';
        const finish = (prices: ModelPrices | null) => {
            if (read.signal.aborted || this._read !== read) return;
            this._prices = prices ?? 'unavailable';
            this.host.requestUpdate();
            this._nextRead = window.setTimeout(() => {
                this.load(client, companyId, userId);
                this.host.requestUpdate();
            }, PRICE_REFRESH_MS);
        };
        void client.modelPrices(companyId, userId, read.signal).then(finish, () => finish(null));
    }

    render(item: ModelPickerItem | undefined, selected: ChatPreference, locale: string, items: ModelPickerItem[]) {
        if (!item || item.disabledReason) return nothing;
        const payment = modelPayment(item.selection, locale);
        if (!payment) return nothing;
        const prices = this._prices;
        // A touch user must be able to compare paid options before the first tap.
        const compare = prices !== null && (payment.route === 'free' || payment.route === 'inherit')
            && items.some(row => !row.disabledReason && row.selection && stepRoute(row.selection.provider, false) === 'managed');
        if (payment.route === 'inherit' && !compare) return nothing;
        const switching = modelPayment(selected, locale)?.route === 'free'
            && (payment.route === 'managed' || payment.route === 'byok');
        const unavailable = flowUIText(locale, 'model_payment_unavailable');
        const amount = (value: string | null) => value === null ? unavailable : formatBillingRub(value, locale);
        return html`<div class="estimate" role="status" aria-atomic="true" data-route=${payment.route}>
            ${payment.route === 'free' ? html`<span class="free">${payment.hint}</span>` : nothing}
            ${switching ? html`<span class="change">${flowUIText(locale, payment.route === 'byok'
                ? 'model_payment_switch_external' : 'model_payment_switch')}</span>` : nothing}
            ${payment.route !== 'managed' && !compare ? nothing : !prices || typeof prices === 'string'
                ? html`<strong>${prices === 'loading' ? flowUIText(locale, 'model_payment_loading') : unavailable}</strong>`
                : html`<strong title=${prices.company}>
                        ${compare ? flowUIText(locale, 'model_payment_compare', { company: prices.company }) : prices.company}
                    </strong>
                    <div class="amounts">
                        <span>${flowUIText(locale, 'model_payment_input')}<b>${amount(prices.input)}</b></span>
                        <span>${flowUIText(locale, 'model_payment_output')}<b>${amount(prices.output)}</b></span>
                        <div class="conversion">${flowUIText(locale, 'model_payment_or')}
                            <span>${flowUIText(locale, 'model_payment_usd')}<b>${amount(prices.usd)}</b></span>
                        </div>
                    </div>
                    ${prices.conversion ? html`<span data-conversion>${flowUIText(locale,
                        'model_payment_conversion', conversionTerms(prices.conversion, locale))}</span>` : nothing}`}
            ${compare || payment.route === 'free' ? nothing : html`<span>${payment.hint}</span>`}
        </div>`;
    }
}

export const modelPriceStyles = css`
    .payment {
        flex: none; display: inline-flex; align-items: center; max-width: 100%; box-sizing: border-box;
        font-size: var(--flow-ui-font-size-xs, 12px); line-height: 1.45; font-weight: 580;
        border-radius: var(--flow-ui-radius-full, var(--radius-full)); padding: 2px 8px;
        color: var(--flow-ui-accent); background: var(--flow-ui-accent-muted);
    }
    .payment[data-payment=free] {
        color: var(--flow-ui-success); background: color-mix(in srgb, currentColor 11%, transparent);
    }
    .payment[data-payment=byok], .payment[data-payment=inherit] {
        color: var(--flow-ui-text-secondary); background: var(--flow-ui-surface-hover);
    }
    .payment-row { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 7px; }
    .payment-row .label { min-width: 0; }
    .estimate {
        flex: none; margin: 4px 10px 6px; padding: 10px 12px; border-radius: var(--flow-ui-radius-md);
        display: grid; gap: 5px; background: var(--flow-ui-surface-hover);
        font-size: var(--flow-ui-font-size-xs, 12px); color: var(--flow-ui-text-secondary);
        line-height: 1.4; overflow-wrap: anywhere; max-height: 30vh; overflow: auto;
    }
    .estimate strong {
        color: var(--flow-ui-text); font-size: var(--flow-ui-font-size-sm);
        white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
    }
    .estimate .amounts { display: flex; align-items: center; flex-wrap: wrap; gap: 5px 12px; }
    .amounts span { display: grid; }
    .conversion { display: flex; align-items: center; gap: 8px; }
    .amounts b { font-variant-numeric: tabular-nums; color: var(--flow-ui-text); }
    .estimate .change { color: var(--flow-ui-accent); font-weight: 550; }
    .trigger .payment { white-space: nowrap; }
    .trigger[data-route=free], .trigger[data-route=free] .current, .option .payment-row[data-route=free] .label,
    .estimate .free { color: var(--flow-ui-success); }
    @container (max-width: 440px) {
        .trigger[data-route]:has(.payment) {
            display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 0 4px;
            line-height: 1.15; text-align: start;
        }
        .trigger:has(.payment) .chevron { grid-column: 2; grid-row: 1 / span 2; }
        .trigger .payment {
            display: block; justify-self: start; padding: 0 5px; font-size: 11px;
            overflow: hidden; text-overflow: ellipsis;
        }
    }
`;
