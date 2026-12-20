import { fieldFeedback, type FieldFeedback } from '../../platform-element/field-feedback.js';
import { html, css } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, TemplateResult } from 'lit';
import '../platform-icon.js';
import { PlatformElement } from '../../platform-element/index.js';

/** Preserve precision when the user types more digits than the step. */
function decimalPlaces(value: number): number {
    const raw = String(value);
    const exp = raw.indexOf('e');
    const point = raw.indexOf('.');
    const digits = exp === -1 ? raw.length : exp;
    const fraction = point === -1 ? 0 : digits - point - 1;
    return exp === -1 ? fraction : Math.max(0, fraction - Number(raw.slice(exp + 1)));
}

export class PlatformFieldNumber extends PlatformElement {
    static i18nNamespace = 'platform';

    declare fieldFeedback: FieldFeedback | undefined;

    static override properties: PropertyDeclarations = {
        fieldFeedback: { attribute: false },
        value: {},
        mode: { type: String },
        disabled: { type: Boolean },
        placeholder: { type: String },
        integer: { type: Boolean },
    };

    declare value: number | string | null;
    declare mode: string;
    declare disabled: boolean;
    declare placeholder: string;
    declare integer: boolean;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                display: block;
                min-width: 0;
                width: 100%;
                flex: 1;
            }

            .field-pill-readonly-text {
                font-variant-numeric: tabular-nums;
            }
        `,
    ];

    constructor() {
        super();
        this.value = null;
        this.mode = 'view';
        this.disabled = false;
        this.placeholder = '';
        this.integer = false;
    }

    _onInput(e: InputEvent): void {
        const target = e.target;
        if (!(target instanceof HTMLInputElement)) {
            throw new Error('platform-field-number: input target must be an input');
        }
        const raw = target.value;
        if (target.validity.badInput) return;
        if (raw === '') {
            this._commit(null);
            return;
        }

        const parsed = target.valueAsNumber;
        if (!Number.isFinite(parsed) || (this.integer && !Number.isSafeInteger(parsed))) return;

        this._commit(parsed);
    }

    private _commit(value: number | null): void {
        this.value = value;
        this.dispatchEvent(new CustomEvent('change', {
            detail: { value },
            bubbles: true,
            composed: true,
        }));
    }

    _formatDisplay(val: number | string | null): string | null {
        if (val == null) return null;
        if (typeof val === 'number') {
            return String(val);
        }
        return String(val);
    }

    _nudgeStep(): number {
        return this.integer ? 1 : 0.1;
    }

    private _onStepKey(event: KeyboardEvent): void {
        if (event.isComposing || event.ctrlKey || event.metaKey || event.altKey || event.shiftKey) return;
        if (event.key !== 'ArrowUp' && event.key !== 'ArrowDown') return;
        event.preventDefault();
        this._nudge(event.key === 'ArrowUp' ? 1 : -1);
    }

    private _nudge(direction: -1 | 1): void {
        if (this.mode !== 'edit' || this.disabled) return;
        const root = this.renderRoot;
        const input = root.querySelector('.field-pill-number-input');
        if (!(input instanceof HTMLInputElement)) {
            throw new Error('platform-field-number: input not found');
        }
        const step = this._nudgeStep();
        const raw = input.value.trim();
        let current: number;
        if (raw === '') {
            current = 0;
        } else {
            current = input.valueAsNumber;
            if (!Number.isFinite(current) || (this.integer && !Number.isSafeInteger(current))) {
                return;
            }
        }
        if (input.validity.badInput) return;
        const nextRaw = current + direction * step;
        if (this.integer && !Number.isSafeInteger(nextRaw)) return;
        const precision = Math.min(100, Math.max(decimalPlaces(step), decimalPlaces(current)));
        this._commit(this.integer ? nextRaw : Number(nextRaw.toFixed(precision)));
    }

    private _stepButton(direction: -1 | 1): TemplateResult {
        const increase = direction === 1;
        const label = this.t(increase ? 'platform_field.number_increment' : 'platform_field.number_decrement');
        return html`
            <button type="button"
                class=${increase ? 'field-pill-number-spin-btn field-pill-number-spin-btn-up' : 'field-pill-number-spin-btn field-pill-number-spin-btn-down'}
                aria-label=${label} title=${label}
                ?disabled=${this.disabled}
                @mousedown=${(event: MouseEvent) => event.preventDefault()}
                @click=${() => this._nudge(direction)}>
                <platform-icon name=${increase ? 'plus' : 'minus'} size="18" aria-hidden="true"></platform-icon>
            </button>
        `;
    }

    override render(): TemplateResult {
        if (this.mode === 'view') {
            const formatted = this._formatDisplay(this.value);
            return formatted != null
                ? html`<span class="field-pill-readonly-text">${formatted}</span>`
                : html`<span class="field-pill-empty">${this.t('platform_field.empty_value')}</span>`;
        }

        return html`
            <div class="field-pill-number">
                <input
                    type="number"
                    aria-label=${this.ariaLabel}
                    ${fieldFeedback(this.fieldFeedback)}
                    class="field-pill-input field-pill-number-input"
                    step=${this.integer ? '1' : 'any'}
                    .value=${this.value != null ? String(this.value) : ''}
                    placeholder=${this.placeholder}
                    ?disabled=${this.disabled}
                    @input=${this._onInput}
                    @keydown=${this._onStepKey}
                />
                <div class="field-pill-number-spin">
                    ${this._stepButton(-1)}
                    ${this._stepButton(1)}
                </div>
            </div>
        `;
    }
}

customElements.define('platform-field-number', PlatformFieldNumber);
