import { fieldFeedback, type FieldFeedback } from '../../platform-element/field-feedback.js';
import { html, css, nothing } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, TemplateResult } from 'lit';
import { live } from 'lit/directives/live.js';
import { isPlainRecord } from '../../events/payload.js';
import { PlatformElement } from '../../platform-element/index.js';

const ALLOWED_INPUT_TYPES = Object.freeze(['text', 'email', 'password', 'url', 'tel', 'search']) as readonly string[];

export class PlatformFieldString extends PlatformElement {
    static i18nNamespace = 'platform';

    declare fieldFeedback: FieldFeedback | undefined;

    static override properties: PropertyDeclarations = {
        fieldFeedback: { attribute: false },
        value: { type: String },
        mode: { type: String },
        disabled: { type: Boolean },
        placeholder: { type: String },
        ariaLabel: { type: String, attribute: 'aria-label' },
        inputType: { type: String, attribute: 'input-type' },
        suggestions: { type: Array },
        required: { type: Boolean },
        pattern: { type: String },
        minLength: { type: Number, attribute: 'minlength' },
        maxLength: { type: Number, attribute: 'maxlength' },
    };

    declare value: string | null;
    declare mode: string;
    declare disabled: boolean;
    declare placeholder: string;
    declare ariaLabel: string;
    declare inputType: string;
    declare required: boolean;
    declare pattern?: string;
    declare minLength?: number;
    declare maxLength?: number;
    declare suggestions: unknown[];
    _listId: string;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                display: block;
                min-width: 0;
                flex: 1;
            }

            .field-pill-input {
                min-height: var(--field-pill-number-spin-height);
            }

            .field-pill-readonly-text,
            .field-pill-empty {
                display: block;
                width: 100%;
                min-width: 0;
                box-sizing: border-box;
            }
        `,
    ];

    constructor() {
        super();
        this.value = '';
        this.mode = 'view';
        this.disabled = false;
        this.placeholder = '';
        this.ariaLabel = '';
        this.inputType = 'text';
        this.required = false;
        this.suggestions = [];
        this._listId = `platform-field-string-${Math.random().toString(36).slice(2, 10)}`;
    }

    _onInput(e: InputEvent): void {
        const target = e.target;
        if (!(target instanceof HTMLInputElement)) {
            throw new Error('platform-field-string: input target must be an input');
        }
        this.dispatchEvent(new CustomEvent('change', {
            detail: { value: target.value },
            bubbles: true,
            composed: true,
        }));
    }

    _onManagedFocusIn(): void {
        this.dispatchEvent(new CustomEvent('platform-field-managed-focus-in', {
            bubbles: true,
            composed: true,
        }));
    }

    /** @param {FocusEvent} e */
    _onManagedFocusOut(e: FocusEvent): void {
        this.dispatchEvent(new CustomEvent('platform-field-managed-focus-out', {
            bubbles: true,
            composed: true,
            detail: { relatedTarget: e.relatedTarget },
        }));
    }

    _resolvedInputType(): string {
        if (typeof this.inputType !== 'string' || this.inputType.length === 0) {
            return 'text';
        }
        if (!ALLOWED_INPUT_TYPES.includes(this.inputType as typeof ALLOWED_INPUT_TYPES[number])) {
            throw new Error(
                `platform-field-string: inputType "${this.inputType}" is not allowed. Allowed: ${ALLOWED_INPUT_TYPES.join(', ')}.`,
            );
        }
        return this.inputType;
    }

    _normalizedSuggestions(): { value: string; label?: string }[] {
        const options: { value: string; label?: string }[] = [];
        if (!Array.isArray(this.suggestions)) return options;
        for (const item of this.suggestions) {
            if (typeof item === 'string' && item !== '') {
                options.push({ value: item });
            } else if (isPlainRecord(item) && typeof item.value === 'string' && item.value !== '') {
                options.push(typeof item.label === 'string' && item.label !== ''
                    ? { value: item.value, label: item.label }
                    : { value: item.value });
            }
            if (options.length === 120) break;
        }
        return options;
    }

    override render(): TemplateResult {
        if (this.mode === 'view') {
            const display = this.value != null && this.value !== '';
            if (!display) {
                return html`<span class="field-pill-empty">${(this.t('platform_field.empty_value') || 'platform_field.empty_value')}</span>`;
            }
            const masked = this.inputType === 'password';
            const text = masked ? '\u2022'.repeat(Math.min(String(this.value).length, 12)) : this.value;
            return html`<span class="field-pill-readonly-text">${text}</span>`;
        }

        const t = this._resolvedInputType();
        const suggestions = this._normalizedSuggestions();
        return html`
            <input
                type=${t}
                inputmode=${this.inputMode || nothing}
                class="field-pill-input"
                .value=${live(this.value === null || this.value === undefined ? '' : this.value)}
                placeholder=${this.placeholder}
                aria-label=${this.ariaLabel}
                ${fieldFeedback(this.fieldFeedback)}
                ?required=${this.required}
                pattern=${this.pattern ?? nothing}
                minlength=${this.minLength ?? nothing}
                maxlength=${this.maxLength ?? nothing}
                list=${suggestions.length > 0 ? this._listId : nothing}
                ?disabled=${this.disabled}
                @input=${this._onInput}
                @focusin=${this._onManagedFocusIn}
                @focusout=${this._onManagedFocusOut}
            />
            ${suggestions.length > 0
                ? html`
                    <datalist id=${this._listId}>
                        ${suggestions.map(({ value, label }) => html`<option value=${value} label=${label ?? nothing}></option>`)}
                    </datalist>
                `
                : nothing}
        `;
    }
}

customElements.define('platform-field-string', PlatformFieldString);
