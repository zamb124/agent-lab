import { css, html } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import { formatPlatformCurrencyRub, formatPlatformNumber } from '@platform/lib/utils/format-platform-number.js';
import '@platform/lib/components/fields/platform-field.js';
import '@platform/lib/components/platform-button.js';
import { landingStoryStyles } from './landing-story.styles.js';

const fields = ['rate', 'months', 'setup', 'hoursBefore', 'hoursAfter', 'paidBefore', 'paidAfter', 'countBefore', 'countAfter'] as const;
type Field = typeof fields[number];
type Inputs = Partial<Record<Field, number | null>>;

export function compareCosts(values: Inputs) {
    for (const field of fields) {
        const value = values[field];
        if (value == null) return 'incomplete';
        if (!Number.isFinite(value) || value < 0 || value > Number.MAX_SAFE_INTEGER) return 'invalid';
        if ((field === 'months' || field.startsWith('count')) && !Number.isSafeInteger(value)) return 'invalid';
    }
    const { rate, months, setup, hoursBefore, hoursAfter, paidBefore, paidAfter, countBefore, countAfter } = values as Record<Field, number>;
    if (!months) return 'invalid';
    if (!countBefore || !countAfter) return 'no_answers';
    const monthBefore = hoursBefore * rate + paidBefore;
    const monthAfter = hoursAfter * rate + paidAfter + setup / months;
    if ([monthBefore, monthAfter, setup + paidAfter].some(total => total * 100 > Number.MAX_SAFE_INTEGER)) return 'invalid';
    const before = Number((monthBefore / countBefore).toFixed(2));
    const after = Number((monthAfter / countAfter).toFixed(2));
    return { before, after, firstMonth: setup + paidAfter, hours: hoursBefore - hoursAfter, sameVolume: countBefore === countAfter };
}

export class LandingCosts extends PlatformElement {
    static i18nNamespace = 'landing';
    static override properties = { values: { state: true } };
    declare private values: Inputs;
    private readonly _invalid = new Set<Field>();

    constructor() {
        super();
        this.values = {};
    }

    static override styles = [PlatformElement.styles, landingStoryStyles, css`
        .router {
            padding-block: var(--space-4);
            border-block: 1px solid var(--marketing-cosmic-line-strong);
        }
        .router a { display: inline-block; }
        details { margin-top: var(--space-6); }
        summary {
            cursor: pointer;
            font-size: 1.15rem;
            padding: var(--space-3) 0;
            color: var(--marketing-cosmic-cyan);
        }
        .inputs {
            display: grid;
            grid-template-columns: repeat(2, minmax(0, 1fr));
            gap: var(--space-4);
            margin: var(--space-5) 0;
        }
        .common { grid-template-columns: repeat(3, minmax(0, 1fr)); }
        output {
            display: grid;
            gap: var(--space-2);
            margin-block: var(--space-4);
            background: var(--marketing-cosmic-panel-bg);
            border: 1px solid var(--marketing-cosmic-panel-border);
            border-radius: var(--radius-lg);
            padding: var(--space-5);
            overflow-wrap: anywhere;
        }
        output strong { color: var(--marketing-cosmic-cyan); font-size: 1.25rem; }
        @media (max-width: 650px) {
            .inputs { grid-template-columns: 1fr; }
        }
    `];

    private _field(key: Field) {
        return html`<platform-field type="number" mode="edit" data-cost=${key}
            .label=${this.t('costs.' + key)} .value=${this.values[key] ?? null}
            @input=${(event: InputEvent) => {
                const input = event.composedPath()[0];
                if (input instanceof HTMLInputElement && input.validity.badInput) {
                    this._invalid.add(key);
                    this.requestUpdate();
                }
            }}
            @change=${(event: CustomEvent<{ value: number | null }>) => {
                if (!(event instanceof CustomEvent)) return;
                this._invalid.delete(key);
                this.values = { ...this.values, [key]: event.detail.value };
            }}></platform-field>`;
    }

    private _result() {
        if (this._invalid.size) return this.t('costs.invalid');
        const result = compareCosts(this.values);
        if (typeof result === 'string') return this.t('costs.' + result);
        const rub = (amount: number) => formatPlatformCurrencyRub(amount, this.platformLocale);
        const difference = Math.round(result.before * 100) - Math.round(result.after * 100);
        const hours = formatPlatformNumber(Math.abs(result.hours), this.platformLocale);
        return html`
            <strong>${this.t('costs.result', { before: rub(result.before), after: rub(result.after) })}</strong>
            <p>${difference === 0 ? this.t('costs.same') : this.t(difference > 0 ? 'costs.lower' : 'costs.higher', { amount: rub(Math.abs(difference) / 100) })}</p>
            <p>${this.t('costs.first_month', { amount: rub(result.firstMonth) })}</p>
            <p>${!result.sameVolume ? this.t('costs.volume') : result.hours === 0 ? this.t('costs.same_time') :
                this.t(result.hours > 0 ? 'costs.less_time' : 'costs.more_time', { hours })}</p>
        `;
    }

    override render() {
        const prefix = this.platformLocale === 'en' ? '/en' : '';
        return html`
            <h2>${this.t('costs.title')}</h2>
            <div class="columns">
                ${['base', 'usage', 'help'].map(key => html`
                    <article><h3>${this.t('costs.' + key)}</h3><p>${this.t('costs.' + key + '_text')}</p></article>
                `)}
            </div>
            <p class="router">${this.t('costs.router')} <a href=${prefix + '/products/ai-router'}>${this.t('costs.router_link')}</a></p>
            <details>
                <summary>${this.t('costs.compare')}</summary>
                <p>${this.t('costs.instructions')}</p>
                <div class="inputs common">${fields.slice(0, 3).map(key => this._field(key))}</div>
                <div class="inputs">${fields.slice(3).map(key => this._field(key))}</div>
                <p class="note">${this.t('costs.formula')}</p>
                <output aria-live="polite">${this._result()}</output>
                <platform-button variant="secondary" @click=${() => { this._invalid.clear(); this.values = {}; }}>${this.t('costs.reset')}</platform-button>
            </details>
        `;
    }
}

customElements.define('landing-costs', LandingCosts);
