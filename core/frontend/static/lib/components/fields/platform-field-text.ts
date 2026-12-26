import { fieldFeedback, type FieldFeedback } from '../../platform-element/field-feedback.js';
import { html, css } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, TemplateResult } from 'lit';
import { live } from 'lit/directives/live.js';
import { PlatformElement } from '../../platform-element/index.js';

export class PlatformFieldText extends PlatformElement {
    static i18nNamespace = 'platform';

    declare fieldFeedback: FieldFeedback | undefined;

    static override properties: PropertyDeclarations = {
        fieldFeedback: { attribute: false },
        value: { type: String },
        mode: { type: String },
        disabled: { type: Boolean },
        placeholder: { type: String },
        ariaLabel: { type: String, attribute: 'aria-label' },
    };

    declare value: string | null;
    declare mode: string;
    declare disabled: boolean;
    declare placeholder: string;
    declare ariaLabel: string;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                display: block;
                min-width: 0;
                width: 100%;
            }
            :host([heading]) textarea.field-pill-textarea {
                field-sizing: content;
                display: block;
                font-size: var(--field-pill-input-size);
                line-height: 1.2;
                font-weight: var(--font-bold);
                letter-spacing: -0.025em;
                overflow-wrap: anywhere;
                min-height: 1.2em;
                resize: none;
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
    }

    _onInput(e: InputEvent): void {
        const target = e.target;
        if (!(target instanceof HTMLTextAreaElement)) {
            throw new Error('platform-field-text: input target must be a textarea');
        }
        this.dispatchEvent(new CustomEvent('change', {
            detail: { value: target.value },
            bubbles: true,
            composed: true,
        }));
    }

    override render(): TemplateResult {
        if (this.mode === 'view') {
            const display = this.value != null && this.value !== '';
            return display
                ? html`<span class="field-pill-readonly-text">${this.value}</span>`
                : html`<span class="field-pill-empty">${(this.t('platform_field.empty_value') || 'platform_field.empty_value')}</span>`;
        }

        return html`
            <textarea
                rows=${this.hasAttribute('heading') ? 1 : 2}
                class="field-pill-textarea"
                .value=${live(this.value === null || this.value === undefined ? '' : this.value)}
                placeholder=${this.placeholder}
                aria-label=${this.ariaLabel}
                ${fieldFeedback(this.fieldFeedback)}
                ?disabled=${this.disabled}
                @input=${this._onInput}
            ></textarea>
        `;
    }
}

customElements.define('platform-field-text', PlatformFieldText);
