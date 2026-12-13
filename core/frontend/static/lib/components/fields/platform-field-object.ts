import { html, css } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, TemplateResult } from 'lit';
import { PlatformElement } from '../../platform-element/index.js';

export class PlatformFieldObject extends PlatformElement {
    static i18nNamespace = 'platform';

    static override properties: PropertyDeclarations = {
        value: { type: Object },
        mode: { type: String },
        disabled: { type: Boolean },
    };

    declare value: unknown;
    declare mode: string;
    declare disabled: boolean;
    _jsonError: string;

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
        this._jsonError = '';
    }

    _onInput(e: InputEvent): void {
        const target = e.target;
        if (!(target instanceof HTMLTextAreaElement)) {
            throw new Error('platform-field-object: input target must be a textarea');
        }
        const raw = target.value.trim();
        if (raw === '') {
            this._jsonError = '';
            this.requestUpdate();
            this.dispatchEvent(new CustomEvent('change', {
                detail: { value: null },
                bubbles: true,
                composed: true,
            }));
            return;
        }

        try {
            const parsed: unknown = JSON.parse(raw);
            if (parsed === null || typeof parsed !== 'object' || Array.isArray(parsed)) {
                throw new SyntaxError('Expected an object');
            }
            this._jsonError = '';
            this.requestUpdate();
            this.dispatchEvent(new CustomEvent('change', {
                detail: { value: parsed },
                bubbles: true,
                composed: true,
            }));
        } catch (err) {
            if (!(err instanceof SyntaxError)) throw err;
            this._jsonError = this.t('platform_field.invalid_object');
            this.requestUpdate();
        }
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

        return html`
            <textarea
                aria-label=${this.ariaLabel}
                aria-invalid=${this._jsonError !== ''}
                class="field-pill-textarea"
                .value=${this._serialize(this.value)}
                placeholder=${(this.t('platform_field.object_placeholder') || 'platform_field.object_placeholder')}
                ?disabled=${this.disabled}
                @input=${this._onInput}
            ></textarea>
            ${this._jsonError ? html`<div class="json-error" role="alert">${this._jsonError}</div>` : ''}
        `;
    }
}

customElements.define('platform-field-object', PlatformFieldObject);
