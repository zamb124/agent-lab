/**
 * platform-picker-card — selectable glass card для picker modals (policy, preset, library).
 */
import { html, css, nothing } from 'lit';
import { styleMap } from 'lit/directives/style-map.js';
import type { CSSResultGroup, PropertyDeclarations, TemplateResult } from 'lit';
import { PlatformElement } from '../platform-element/index.js';
import { glassStyles } from '../styles/shared/glass.styles.js';
import './platform-icon.js';

/** Layout follows available panel width, including sidebars and narrow dialogs. */
export const pickerGridStyles = css`
    .picker-grid {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(min(100%, 14rem), 1fr));
        gap: var(--space-3);
        align-items: stretch;
        align-content: start;
        min-width: 0;
    }
    .picker-grid--catalog {
        grid-template-columns: repeat(auto-fill, minmax(min(100%, 12rem), 1fr));
        --platform-picker-card-padding: var(--space-3);
    }
    .picker-grid--rows {
        grid-template-columns: repeat(auto-fill, minmax(min(100%, 18rem), 1fr));
        gap: var(--space-2);
    }
    .picker-grid--compact {
        grid-template-columns: repeat(auto-fit, minmax(min(100%, 9rem), 1fr));
        gap: var(--space-2);
        --platform-picker-card-padding: var(--space-3);
    }
    .picker-grid > platform-empty-state { grid-column: 1 / -1; }
`;

export class PlatformPickerCard extends PlatformElement {
    static override properties: PropertyDeclarations = {
        row: { type: Boolean, reflect: true },
        selected: { type: Boolean, reflect: true },
        icon: { type: String },
        iconBackground: { type: String, attribute: 'icon-background' },
        title: { type: String },
        subtitle: { type: String },
        value: { type: String },
        disabled: { type: Boolean, reflect: true },
    };

    declare row: boolean;
    declare selected: boolean;
    declare icon: string;
    declare iconBackground: string;
    declare title: string;
    declare subtitle: string;
    declare value: string;
    declare disabled: boolean;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        glassStyles,
        css`
            :host {
                display: block;
                position: relative;
                min-width: 0;
            }

            .picker-card {
                display: flex;
                flex-direction: column;
                align-items: flex-start;
                gap: var(--space-2);
                width: 100%;
                height: 100%;
                box-sizing: border-box;
                padding: var(--platform-picker-card-padding, var(--space-4));
                border-radius: var(--radius-xl);
                text-align: left;
                cursor: pointer;
                color: inherit;
                font: inherit;
                min-width: 0;
                overflow: hidden;
            }

            :host([row]) {
                display: grid;
                grid-template-columns: minmax(0, 1fr) auto;
                align-items: center;
                background: var(--glass-solid-strong);
                border: 1px solid var(--glass-border-medium);
                border-radius: var(--radius-xl);
                transition: var(--motion-transition-interactive);
            }
            :host([row]:hover) {
                background: var(--glass-solid-medium);
                border-color: var(--selection-stroke);
            }
            :host([row]) .picker-card {
                display: grid;
                grid-template-columns: auto minmax(0, 1fr);
                align-content: center;
                align-items: center;
                gap: var(--space-1) var(--space-3);
                padding: var(--space-3);
            }
            :host([row]) .picker-icon {
                grid-row: 1 / span 2;
                background: var(--accent-subtle);
            }
            :host([row]) .picker-title { font-size: var(--text-base); }
            :host([row]) .picker-title:last-of-type { grid-row: span 2; }
            :host([row]) .picker-subtitle { font-size: var(--text-sm); }
            :host([row]) ::slotted(:not([slot])) { grid-column: 2; }
            :host([row]) ::slotted([slot="action"]) {
                margin-inline-end: var(--space-3);
            }

            .picker-card:focus-visible {
                outline: var(--focus-outline);
            }

            :host(:not([row])) ::slotted([slot="action"]) {
                position: absolute;
                inset-block-start: var(--space-3);
                inset-inline-end: var(--space-3);
            }

            :host([disabled]) .picker-card {
                opacity: var(--opacity-disabled);
                cursor: not-allowed;
                pointer-events: none;
            }

            :host([selected]) .picker-card {
                border-color: color-mix(in srgb, var(--accent), transparent 40%);
                background: color-mix(in srgb, var(--accent-subtle), var(--glass-solid-subtle) 55%);
                box-shadow: var(--glass-shadow-medium), 0 0 0 1px color-mix(in srgb, var(--accent), transparent 55%);
            }

            .picker-icon {
                width: 44px;
                height: 44px;
                display: inline-flex;
                align-items: center;
                justify-content: center;
                border-radius: var(--radius-lg);
                background: var(--glass-solid-medium);
                color: var(--accent);
                flex-shrink: 0;
            }

            .picker-icon.accented {
                color: var(--text-inverse);
            }
            .picker-icon ::slotted(*) {
                max-inline-size: 100%;
                max-block-size: 100%;
            }
            .picker-icon ::slotted(img) {
                object-fit: contain;
                width: 65%;
                height: 65%;
            }
            :host([selected]) .picker-icon:not(.accented) {
                background: var(--accent-subtle);
            }

            .picker-title {
                font-size: var(--text-sm);
                font-weight: var(--font-semibold);
                color: var(--text-primary);
                width: 100%;
                min-width: 0;
                word-break: break-word;
            }

            .picker-subtitle {
                font-size: var(--text-xs);
                line-height: var(--leading-normal);
                color: var(--text-secondary);
                width: 100%;
                min-width: 0;
                word-break: break-word;
            }

            ::slotted(:not([slot='icon'], [slot='action'])) {
                width: 100%;
                min-width: 0;
            }
        `,
    ];

    constructor() {
        super();
        this.row = false;
        this.selected = false;
        this.icon = '';
        this.iconBackground = '';
        this.title = '';
        this.subtitle = '';
        this.value = '';
        this.disabled = false;
    }

    _onActivate(event: Event): void {
        if (this.disabled) {
            return;
        }
        event.preventDefault();
        this.emit('select', { value: this.value });
    }

    _onClick(event: MouseEvent): void {
        this._onActivate(event);
    }

    _onKeydown(event: KeyboardEvent): void {
        if (event.repeat || (event.key !== 'Enter' && event.key !== ' ')) {
            return;
        }
        this._onActivate(event);
    }

    override render(): TemplateResult {
        const iconSlot = html`
            <div class=${this.iconBackground ? 'picker-icon accented' : 'picker-icon'}
                aria-hidden="true" style=${styleMap({ background: this.iconBackground })}>
                <slot name="icon">
                    ${this.icon.length > 0
                        ? html`<platform-icon name=${this.icon} size="22"></platform-icon>`
                        : nothing}
                </slot>
            </div>
        `;

        return html`
            <article
                class=${this.row ? 'picker-card' : 'picker-card glass-subtle glass-interactive'}
                tabindex=${this.disabled ? '-1' : '0'}
                role="button"
                aria-pressed=${this.row ? nothing : String(this.selected)}
                aria-disabled=${this.disabled ? 'true' : 'false'}
                @click=${this._onClick}
                @keydown=${this._onKeydown}
            >
                <slot name="preview">${iconSlot}</slot>
                <div class="picker-title">${this.title}</div>
                ${this.subtitle.length > 0
                    ? html`<div class="picker-subtitle">${this.subtitle}</div>`
                    : nothing}
                <slot></slot>
            </article>
            ${this.disabled ? nothing : html`<slot name="action"></slot>`}
        `;
    }
}

customElements.define('platform-picker-card', PlatformPickerCard);
