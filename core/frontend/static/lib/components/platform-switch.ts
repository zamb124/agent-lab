import { html, css } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult } from 'lit';
import { PlatformElement } from '../platform-element/index.js';

export class PlatformSwitch extends PlatformElement {
    static override properties: PropertyDeclarations = {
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
            :host {
                display: inline-flex;
                align-items: center;
                gap: var(--space-2);
            }

            .switch {
                position: relative;
                width: 44px;
                height: 26px;
                border: none;
                border-radius: var(--radius-full);
                padding: 0;
                background: var(--control-border);
                cursor: pointer;
                transition: background var(--motion-duration-micro) ease;
                flex-shrink: 0;
            }

            .switch::after {
                content: '';
                position: absolute;
                top: 3px;
                left: 3px;
                width: 20px;
                height: 20px;
                border-radius: 50%;
                background: var(--switch-thumb);
                box-shadow: var(--glass-shadow-subtle);
                transition: transform var(--motion-duration-micro) ease;
            }

            :host([checked]) .switch {
                background: var(--accent);
            }

            :host([checked]) .switch::after {
                background: var(--text-on-accent);
                transform: translateX(18px);
            }

            :host([size="sm"]) .switch {
                width: 36px;
                height: 20px;
            }

            :host([size="sm"]) .switch::after {
                width: 14px;
                height: 14px;
                top: 3px;
                left: 3px;
            }

            :host([size="sm"][checked]) .switch::after {
                transform: translateX(16px);
            }

            .label {
                font-size: var(--text-sm);
                color: var(--text-primary);
                user-select: none;
                cursor: pointer;
            }

            :host([disabled]) .label {
                cursor: not-allowed;
            }

            :host([disabled]) .switch {
                opacity: var(--opacity-disabled);
                cursor: not-allowed;
            }

            .switch:focus-visible {
                outline: 2px solid var(--accent);
                outline-offset: 2px;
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
                aria-checked=${this.checked ? 'true' : 'false'}
                ?disabled=${this.disabled}
                @click=${this._toggle}
            ></button>
            ${this.label
                ? html`<span class="label" @click=${this._toggle}>${this.label}</span>`
                : ''}
        `;
    }
}

customElements.define('platform-switch', PlatformSwitch);
