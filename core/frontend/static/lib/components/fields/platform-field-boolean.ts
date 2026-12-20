import type { FieldFeedback } from '../../platform-element/field-feedback.js';
import { html, css } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, TemplateResult } from 'lit';
import { PlatformElement } from '../../platform-element/index.js';
import '../platform-switch.js';

export class PlatformFieldBoolean extends PlatformElement {
    static i18nNamespace = 'platform';

    declare fieldFeedback: FieldFeedback | undefined;

    static override properties: PropertyDeclarations = {
        fieldFeedback: { attribute: false },
        ariaLabel: { type: String, attribute: 'aria-label' },
        value: { type: Boolean },
        mode: { type: String },
        disabled: { type: Boolean },
    };

    declare value: boolean | null;
    declare mode: string;
    declare disabled: boolean;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                display: block;
                min-width: 0;
            }

            .view-value {
                font-size: var(--text-sm);
            }

            .view-true {
                color: var(--success);
            }

            .view-false {
                color: var(--text-secondary);
            }
        `,
    ];

    constructor() {
        super();
        this.value = false;
        this.mode = 'view';
        this.disabled = false;
    }

    override render(): TemplateResult {
        if (this.mode === 'view') {
            if (this.value == null) {
                return html`<span class="field-pill-empty">${(this.t('platform_field.empty_value') || 'platform_field.empty_value')}</span>`;
            }
            const label = this.value
                ? (this.t('platform_field.boolean_true') || 'platform_field.boolean_true')
                : (this.t('platform_field.boolean_false') || 'platform_field.boolean_false');
            const cls = this.value ? 'view-true' : 'view-false';
            return html`<span class="field-pill-readonly-text view-value ${cls}">${label}</span>`;
        }

        return html`
            <platform-switch
                .ariaLabel=${this.ariaLabel}
                .fieldFeedback=${this.fieldFeedback}
                ?checked=${!!this.value}
                ?disabled=${this.disabled}
            ></platform-switch>
        `;
    }
}

customElements.define('platform-field-boolean', PlatformFieldBoolean);
