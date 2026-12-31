/**
 * Компонент Glass Button
 * Кнопка с glass morphism-эффектом
 */
import { html, css } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, TemplateResult } from 'lit';
import { PlatformElement } from '../platform-element/index.js';
import './platform-spinner.js';

export class GlassButton extends PlatformElement {
    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                display: inline-block;
            }
            
            button {
                display: inline-flex;
                align-items: center;
                justify-content: center;
                gap: var(--space-2);
                padding: var(--space-2) var(--space-4);
                font-size: var(--text-sm);
                font-weight: var(--font-medium);
                border-radius: var(--control-radius);
                border: 1px solid transparent;
                cursor: pointer;
                transition: var(--motion-transition-interactive);
                white-space: nowrap;
                text-decoration: none;
                user-select: none;
            }
            
            button:disabled {
                opacity: 0.5;
                cursor: not-allowed;
                pointer-events: none;
            }
            
            .primary {
                color: var(--text-on-accent);
                background: var(--accent);
                border-color: var(--accent);
            }
            
            .primary:hover:not(:disabled) {
                background: var(--accent-hover);
                border-color: var(--accent-hover);
                box-shadow: var(--accent-glow);
            }
            
            .secondary {
                color: var(--text-secondary);
                background: var(--glass-tint-subtle);
                border-color: var(--border-subtle);
            }
            
            .secondary:hover:not(:disabled) {
                color: var(--text-primary);
                background: var(--glass-tint-medium);
                border-color: var(--border-default);
            }
            
            .danger {
                color: var(--platform-btn-danger-text);
                background: var(--platform-btn-danger-bg);
            }
            
            .danger:hover:not(:disabled) {
                background: var(--platform-btn-danger-bg-hover);
                box-shadow: var(--error-glow);
            }

            .danger:active:not(:disabled) {
                background: var(--platform-btn-danger-bg-pressed);
            }
            
            .ghost {
                color: var(--text-secondary);
                background: transparent;
                border-color: transparent;
            }
            
            .ghost:hover:not(:disabled) {
                color: var(--text-primary);
                background: var(--glass-tint-subtle);
            }
            
            .sm {
                padding: var(--space-1) var(--space-2);
                font-size: var(--text-xs);
            }
            
            .md {
                padding: var(--space-2) var(--space-4);
                font-size: var(--text-sm);
            }
            
            .lg {
                padding: var(--space-3) var(--space-6);
                font-size: var(--text-base);
            }
            
            .icon-only {
                padding: var(--space-2);
                aspect-ratio: 1;
            }
            
            .loading {
                position: relative;
                pointer-events: none;
            }

            .loading ::slotted(*) {
                visibility: hidden;
            }

            .loading platform-spinner {
                position: absolute;
                top: 50%;
                left: 50%;
                transform: translate(-50%, -50%);
            }
        `
    ];

    static override properties: PropertyDeclarations = {
        variant: { type: String },
        size: { type: String },
        disabled: { type: Boolean },
        loading: { type: Boolean },
        iconOnly: { type: Boolean },
        type: { type: String },
    };

    declare variant: string;
    declare size: string;
    declare disabled: boolean;
    declare loading: boolean;
    declare iconOnly: boolean;
    declare type: string;

    constructor() {
        super();
        this.variant = 'primary';
        this.size = 'md';
        this.disabled = false;
        this.loading = false;
        this.iconOnly = false;
        this.type = 'button';
    }

    override render(): TemplateResult {
        const parts = [this.variant, this.size];
        if (this.iconOnly) parts.push('icon-only');
        if (this.loading) parts.push('loading');

        return html`
            <button
                type=${this.type}
                class=${parts.join(' ')}
                ?disabled=${this.disabled || this.loading}
            >
                ${this.loading ? html`<platform-spinner size="sm"></platform-spinner>` : ''}
                <slot></slot>
            </button>
        `;
    }
}

customElements.define('glass-button', GlassButton);
