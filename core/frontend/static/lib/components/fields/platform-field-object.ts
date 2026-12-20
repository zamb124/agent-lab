import { fieldFeedback, type FieldFeedback } from '../../platform-element/field-feedback.js';
import { html, css } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult } from 'lit';
import { PlatformElement } from '../../platform-element/index.js';

export class PlatformFieldObject extends PlatformElement {
    static i18nNamespace = 'platform';

    declare fieldFeedback: FieldFeedback | undefined;

    static override properties: PropertyDeclarations = {
        fieldFeedback: { attribute: false },
        value: { type: Object },
        mode: { type: String },
        disabled: { type: Boolean },
    };

    declare value: unknown;
    declare mode: string;
    declare disabled: boolean;
    private draft: { text: string; value: unknown; invalid: boolean } | undefined;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                display: block;
                min-width: 0;
            }

            .view-json {
                font-family: var(--font-mono);
                font-size: var(--text-xs);
                color: var(--text-primary);
                background: var(--glass-tint-subtle);
                border: 1px solid var(--glass-border-subtle);
                border-radius: var(--radius-md);
                padding: var(--space-3);
                white-space: pre-wrap;
                word-break: break-word;
                max-height: 200px;
                overflow-y: auto;
            }

            .field-pill-textarea {
                font-family: var(--font-mono);
                font-size: var(--text-xs);
                min-height: 100px;
            }

            .json-error {
                font-size: var(--text-xs);
                color: var(--error);
                margin-top: var(--space-1);
            }
        `,
    ];

    constructor() {
        super();
        this.value = null;
        this.mode = 'view';
        this.disabled = false;
    }

    override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        if (changed.has('mode') || (changed.has('value') && this.value !== this.draft?.value)) {
            this.draft = undefined;
        }
    }

    _onInput(e: InputEvent): void {
        const target = e.target;
        if (!(target instanceof HTMLTextAreaElement)) {
            throw new Error('platform-field-object: input target must be a textarea');
        }
        const text = target.value;
        let value: unknown;
        try {
            value = text.trim() === '' ? null : JSON.parse(text);
            if (text.trim() && (value === null || typeof value !== 'object' || Array.isArray(value))) {
                throw new SyntaxError('Expected an object');
            }
        } catch (error) {
            if (!(error instanceof SyntaxError)) throw error;
            this.draft = { text, value: this.value, invalid: true };
            this.requestUpdate();
            return;
        }
        this.draft = { text, value, invalid: false };
        this.requestUpdate();
        this.emit('change', { value });
    }

    _serialize(val: unknown): string {
        if (val == null) return '';
        return JSON.stringify(val, null, 2);
    }

    override render(): TemplateResult {
        if (this.mode === 'view') {
            if (this.value == null || (typeof this.value === 'object' && Object.keys(this.value).length === 0)) {
                return html`<span class="field-pill-empty">${(this.t('platform_field.empty_value') || 'platform_field.empty_value')}</span>`;
            }
            return html`<pre class="view-json">${this._serialize(this.value)}</pre>`;
        }

        const error = this.draft?.invalid ? this.t('platform_field.invalid_object') : '';
        return html`
            <textarea
                aria-label=${this.ariaLabel}
                ${fieldFeedback(this.fieldFeedback, error)}
                class="field-pill-textarea"
                .value=${this.draft?.text ?? this._serialize(this.value)}
                placeholder=${(this.t('platform_field.object_placeholder') || 'platform_field.object_placeholder')}
                ?disabled=${this.disabled}
                @input=${this._onInput}
            ></textarea>
            ${error ? html`<div class="json-error" role="alert">${error}</div>` : ''}
        `;
    }
}

customElements.define('platform-field-object', PlatformFieldObject);
