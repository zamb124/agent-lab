import { fieldFeedback, type FieldFeedback } from '../platform-element/field-feedback.js';
import { html, css } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult } from 'lit';
import { PlatformElement } from '../platform-element/index.js';

export class PlatformSwitch extends PlatformElement {
    declare fieldFeedback: FieldFeedback | undefined;

    static override properties: PropertyDeclarations = {
        fieldFeedback: { attribute: false },
        checked: { type: Boolean, reflect: true },
        disabled: { type: Boolean, reflect: true },
        label: { type: String },
        ariaLabel: { type: String, attribute: 'aria-label' },
        size: { type: String, reflect: true },
    };

    declare checked: boolean;
    declare disabled: boolean;
    declare label: string;
    declare size: string;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host { display: inline-flex; }

            .switch {
                -webkit-tap-highlight-color: transparent;
                display: inline-flex;
                align-items: center;
                justify-content: center;
                gap: var(--space-2);
                border: none;
                padding: 0;
                background: transparent;
                color: var(--text-primary);
                font: inherit;
                font-size: var(--text-sm);
                text-align: start;
                cursor: pointer;
                border-radius: var(--radius-md);
                user-select: none;
            }

            .track {
                position: relative;
                flex: none;
                width: 44px;
                height: 26px;
                border-radius: var(--radius-full);
                background: var(--control-border);
                transition: var(--motion-transition-colors);
            }

            .track::after {
                content: '';
                position: absolute;
                inset: 3px auto 3px 3px;
                aspect-ratio: 1;
                border-radius: 50%;
                background: var(--switch-thumb);
                box-shadow: var(--glass-shadow-subtle);
                transition: transform var(--motion-duration-micro) ease;
            }

            .switch[aria-checked="true"] .track { background: var(--accent); }
            .switch[aria-checked="true"] .track::after {
                background: var(--text-on-accent);
                transform: translateX(18px);
            }

            :host([size="sm"]) .track { width: 36px; height: 20px; }
            :host([size="sm"]) .switch[aria-checked="true"] .track::after {
                transform: translateX(16px);
            }

            @media (hover: hover) and (pointer: fine) {
                .switch:enabled:hover .track { box-shadow: var(--platform-btn-edge); }
            }
            .switch:enabled:active .track {
                transition: none;
                box-shadow: var(--platform-btn-edge-pressed);
            }
            .switch:disabled {
                opacity: var(--opacity-disabled);
                cursor: not-allowed;
            }
            .switch:focus-visible {
                outline: var(--focus-outline);
                outline-offset: var(--space-1);
            }
            @media (pointer: coarse), (hover: none) {
                .switch {
                    min-width: var(--control-min-tap-target);
                    min-height: var(--control-min-tap-target);
                }
            }
            @media (forced-colors: active) {
                .track, .track::after { outline: 1px solid ButtonText; }
                .switch:disabled .track, .switch:disabled .track::after { outline-color: GrayText; }
            }
        `,
    ];

    constructor() {
        super();
        this.checked = false;
        this.disabled = false;
        this.label = '';
        this.size = 'md';
    }

    override willUpdate(changedProps: PropertyValues<this>): void {
        super.willUpdate(changedProps);
        if (changedProps.has('size')) {
            const v = this.size;
            if (v !== 'md' && v !== 'sm') {
                throw new Error(
                    `platform-switch: size must be "md" or "sm", got "${v}"`,
                );
            }
        }
    }

    /** Публичный переключатель для host-строк (platform-field boolean row). */
    toggle(): void {
        this._toggle();
    }

    _toggle(): void {
        if (this.disabled) {
            return;
        }
        this.checked = !this.checked;
        this.dispatchEvent(new CustomEvent('change', {
            detail: { value: this.checked },
            bubbles: true,
            composed: true,
        }));
    }

    override render(): TemplateResult {
        return html`
            <button
                type="button"
                class="switch"
                role="switch"
                aria-label=${this.ariaLabel ? this.ariaLabel : this.label}
                ${fieldFeedback(this.fieldFeedback)}
                aria-checked=${this.checked ? 'true' : 'false'}
                ?disabled=${this.disabled}
                @click=${this._toggle}
            >
                <span class="track" aria-hidden="true"></span>
                ${this.label ? html`<span class="label">${this.label}</span>` : ''}
            </button>
        `;
    }
}

customElements.define('platform-switch', PlatformSwitch);
