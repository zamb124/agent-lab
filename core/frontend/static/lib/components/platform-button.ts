/** Команда платформы. Ссылка и нативная кнопка формы используют те же buttonStyles. */
import { menuItem } from '../styles/shared/action-menu.styles.js';
import { buttonStyles } from '../styles/shared/button.styles.js';
import { html, css, nothing } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult } from 'lit';
import { PlatformElement } from '../platform-element/index.js';
import './platform-spinner.js';
import './platform-icon.js';

export class PlatformButton extends PlatformElement {
    static override styles: CSSResultGroup = [buttonStyles, css`
        :host {
            display: inline-flex;
            font-family: var(--font-sans);
            font-feature-settings: var(--font-feature-sans);
            max-width: 100%;
            box-sizing: border-box;
        }

        :host([icon-only]) {
            flex: 0 0 auto;
            border-radius: var(--radius-full);
        }

        button.ghost[aria-expanded="true"]:not(:active) {
            background: var(--glass-solid-medium);
            color: var(--text-primary);
        }

        :host([block]) {
            display: flex;
            width: 100%;
            max-width: 100%;
            min-width: 0;
            box-sizing: border-box;
        }

        :host([block]) button {
            width: 100%;
            max-width: 100%;
            min-width: 0;
            justify-content: flex-start;
            white-space: normal;
            text-align: left;
            overflow: hidden;
        }

        button {
            position: relative;
            min-width: 0;
            max-width: 100%;
        }

        /* Блокируем повтор сразу. До порога оставляем исходную подпись. */
        button.btn[aria-busy="true"] {
            opacity: 1;
            cursor: progress;
        }

        button[aria-busy="true"] > :not(platform-spinner) {
            animation: pending-label var(--duration-instant) step-end forwards;
        }

        @keyframes pending-label {
            from { opacity: 1; }
            to { opacity: 0; }
        }

        button[aria-busy="true"] slot {
            display: flex;
            align-items: center;
            gap: var(--space-2);
        }

        .command-label {
            display: var(--platform-command-label, inline);
            overflow: hidden;
            text-overflow: ellipsis;
        }

        :host([icon]:not([icon-only])) button {
            padding: var(--platform-command-padding, var(--btn-padding));
            width: var(--platform-command-width, auto);
        }

        platform-spinner {
            animation: pending-label var(--duration-instant) step-start reverse forwards;
            position: absolute;
            inset: 0;
            overflow: clip;
            pointer-events: none;
        }

        button ::slotted(span) {
            min-width: 0;
            overflow: hidden;
            text-overflow: ellipsis;
        }

        :host([density="touch"]) button {
            min-height: var(--control-min-tap-target);
        }

        :host([density="touch"]) {
            --platform-button-icon-size: var(--control-min-tap-target);
            --btn-padding: var(--space-2) var(--space-3);
        }

        :host([density="touch"][toolbar]) {
            --btn-padding: 0 var(--space-3);
        }

        :host([density="touch"][block]) {
            --btn-padding: var(--space-3) var(--space-1);
        }

        :host([density="touch"][block][toolbar]) {
            --btn-padding: 0 var(--space-1);
        }

        :host([density="compact"]) {
            --button-height: var(--control-height-compact);
            --btn-radius: var(--control-radius-compact);
            --btn-padding: 6px 12px;
            --btn-font-size: var(--text-sm);
        }

        :host([density="dense"]) {
            --button-height: var(--control-height-dense);
            --btn-radius: var(--control-radius-dense);
            --btn-padding: 4px 10px;
            --btn-font-size: var(--text-xs);
        }

        :host([icon-only]) button {
            --_icon-side: var(--platform-button-icon-size, var(--control-height-compact));
            min-height: var(--_icon-side);
            width: var(--_icon-side);
            min-width: var(--_icon-side);
            height: var(--_icon-side);
            padding: 0;
            border-radius: inherit;
            line-height: 1;
        }

        :host([icon-only][density="compact"]) {
            --platform-button-icon-size: var(--control-height-dense);
        }

        :host([icon-only][density="dense"]) {
            --platform-button-icon-size: var(--control-height-micro);
        }
        
        :host([toolbar]) { border-radius: var(--radius-full); }
        :host([toolbar]) button.btn { border-radius: inherit; }
        :host([toolbar]) button.btn:focus-visible { outline-offset: -2px; }
        :host([toolbar][icon-only]) { --platform-button-icon-size: var(--button-height); }

        /* The header moves the same command between the row and its action list. */
        :host(:is([slot="more"], [slot="overflow"], [menu-item])) button.btn {
            ${menuItem}
            &:is(:disabled, [aria-busy="true"]) { cursor: not-allowed; }
            outline-offset: 0;
            --_hover: var(--glass-tint-medium);
            --_press: var(--glass-tint-strong);
            box-shadow: none;
            height: auto;
            min-width: 0;
            justify-content: flex-start;
            white-space: normal;
        }
        :host(:is([slot="more"], [slot="overflow"])) .command-label {
            display: block;
            overflow: visible;
            min-width: 0;
        }
        :host(:is([slot="more"], [slot="overflow"])[icon-only]) button::after {
            content: attr(aria-label);
        }
        :host(:is([slot="more"], [slot="overflow"], [menu-item])[danger]) button.btn {
            color: var(--error);
            --_hover: var(--error-bg);
        }

        ::slotted(*) {
            -webkit-text-fill-color: currentColor;
        }

        :host([toolbar][density="compact"]) {
            --button-height: var(--toolbar-action-height);
            --control-min-tap-target: var(--toolbar-action-height);
        }
        :host([toolbar]) button > platform-icon,
        :host([toolbar]) ::slotted(platform-icon) {
            max-width: var(--toolbar-icon-limit, none);
            max-height: var(--toolbar-icon-limit, none);
        }
        /* Reserve room on both sides so expanded hit areas never overlap. */
        @media (pointer: coarse), (hover: none) {
            :host([toolbar][density="compact"]) {
                --_toolbar-hit-inline: var(--toolbar-hit-extension, 0px);
                margin-inline: var(--_toolbar-hit-inline);
            }
        }
        :host([toolbar][density="compact"]) button::before {
            content: '';
            position: absolute;
            inset-inline: calc(-1 * var(--_toolbar-hit-inline, 0px));
            inset-block: calc(-1 * var(--toolbar-hit-extension, 0px));
        }
        @media (max-width: 767px) {
            :host([icon-only][density="default"]) {
                --platform-button-icon-size: var(--control-height);
            }
        }
        @media (pointer: coarse), (hover: none) {
            :host([icon-only]) button {
                min-width: var(--control-min-tap-target);
                min-height: var(--control-min-tap-target);
            }
        }
    `];

    static override properties: PropertyDeclarations = {
        icon: { type: String, reflect: true },
        variant: { type: String },
        disabled: { type: Boolean },
        loading: { type: Boolean },
        type: { type: String },
        density: { type: String, reflect: true },
        iconOnly: { type: Boolean, attribute: 'icon-only', reflect: true },
        block: { type: Boolean, reflect: true },
        ariaLabel: { type: String, attribute: 'aria-label' },
        keyShortcuts: { type: String, attribute: 'aria-keyshortcuts' },
        popupType: { type: String, attribute: 'aria-haspopup' },
        expandedState: { type: String, attribute: 'aria-expanded' },
        pressedState: { type: String, attribute: 'aria-pressed' },
        primary: { type: Boolean, reflect: true },
        accent: { type: Boolean, reflect: true },
        secondary: { type: Boolean, reflect: true },
        danger: { type: Boolean, reflect: true },
        ghost: { type: Boolean, reflect: true },
    };

    declare icon: string | null;
    declare variant: string;
    declare disabled: boolean;
    declare loading: boolean;
    declare type: string;
    declare density: string;
    declare iconOnly: boolean;
    declare block: boolean;
    declare ariaLabel: string;
    declare keyShortcuts: string | null;
    declare popupType: string | null;
    declare expandedState: string | null;
    declare pressedState: string | null;
    declare primary: boolean;
    declare accent: boolean;
    declare secondary: boolean;
    declare danger: boolean;
    declare ghost: boolean;

    constructor() {
        super();
        this.icon = null;
        this.variant = 'primary';
        this.disabled = false;
        this.loading = false;
        this.type = 'button';
        this.density = 'default';
        this.iconOnly = false;
        this.block = false;
        this.ariaLabel = '';
        this.keyShortcuts = null;
        this.popupType = null;
        this.expandedState = null;
        this.pressedState = null;
        this.primary = false;
        this.accent = false;
        this.secondary = false;
        this.danger = false;
        this.ghost = false;
    }

    static override get observedAttributes(): string[] {
        return [...super.observedAttributes, 'size', 'busy'];
    }

    override attributeChangedCallback(name: string, previous: string | null, value: string | null): void {
        if (value !== null && name === 'size') {
            throw new Error(
                'platform-button: "size" attribute is not supported — use density="compact" or density="dense"',
            );
        }
        if (value !== null && name === 'busy') {
            throw new Error(
                'platform-button: "busy" attribute is not supported — use the "loading" property',
            );
        }
        super.attributeChangedCallback(name, previous, value);
    }

    override willUpdate(changedProps: PropertyValues<this>): void {
        super.willUpdate(changedProps);
        if (changedProps.has('density')) {
            const v = this.density;
            if (v !== 'default' && v !== 'compact' && v !== 'dense' && v !== 'touch') {
                throw new Error(
                    `platform-button: density must be "default", "compact", "dense" or "touch", got "${v}"`,
                );
            }
        }
    }

    _isGhostVariant(): boolean {
        return this.ghost || this.variant === 'ghost';
    }

    _effectiveVariant(): string {
        if (this.danger && this._isGhostVariant()) {
            return 'ghost-danger';
        }
        if (this.danger) {
            return 'danger';
        }
        if (this.accent) return 'accent';
        if (this.secondary) {
            return 'secondary';
        }
        if (this._isGhostVariant()) {
            return 'ghost';
        }
        if (this.primary) return 'primary';
        return this.variant;
    }

    override focus(options?: FocusOptions): void {
        this.renderRoot.querySelector('button')?.focus(options);
    }

    override render(): TemplateResult {
        const label =
            typeof this.ariaLabel === 'string' && this.ariaLabel.length > 0
                ? this.ariaLabel
                : (typeof this.title === 'string' && this.title.length > 0 ? this.title : '');
        if (this.icon && !label.trim()) {
            throw new Error('platform-button: icon requires aria-label or title');
        }
        return html`
            <button
                type="${this.type}"
                class="btn ${this._effectiveVariant()}"
                aria-busy=${this.loading ? 'true' : nothing}
                aria-label=${label.length > 0 ? label : nothing}
                aria-keyshortcuts=${this.keyShortcuts || nothing}
                aria-haspopup=${this.popupType || nothing}
                aria-expanded=${this.expandedState === null ? nothing : this.expandedState}
                aria-pressed=${this.pressedState === null ? nothing : this.pressedState}
                title=${label && this.parentElement?.localName !== 'platform-help-hint' ? label : nothing}
                ?disabled=${this.disabled || this.loading}
            >
                ${this.loading ? html`<platform-spinner size="20"></platform-spinner>` : ''}
                ${this.icon ? html`
                    <platform-icon name=${this.icon} size="18" aria-hidden="true"></platform-icon>
                    ${this.iconOnly ? nothing : html`<span class="command-label">${label}</span>`}
                ` : html`<slot></slot>`}
            </button>
        `;
    }
}

customElements.define('platform-button', PlatformButton);
