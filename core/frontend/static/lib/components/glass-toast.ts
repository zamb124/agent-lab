/**
 * Компонент Glass Toast
 * Всплывающее уведомление
 */
import { html, css } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, TemplateResult } from 'lit';
import { PlatformElement } from '../platform-element/index.js';

import { notificationMotionStyles } from '../styles/shared/motion.styles.js';
import { waitForPlatformMotion } from '../utils/motion.js';

export class GlassToast extends PlatformElement {
    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        notificationMotionStyles,
        css`
            :host {
                display: block;
                box-sizing: border-box;
                position: fixed;
                top: max(var(--space-6), env(safe-area-inset-top, 0px));
                right: max(var(--space-6), env(safe-area-inset-right, 0px));
                left: auto;
                z-index: var(--z-toast);
                width: min(80vw, 400px);
            }

            .toast {
                box-sizing: border-box;
                width: 100%;
                display: flex;
                align-items: center;
                gap: var(--space-3);
                padding: var(--space-4);
                background: var(--glass-solid-strong);
                backdrop-filter: blur(var(--glass-blur-strong));
                border: 1px solid var(--glass-border-medium);
                border-radius: var(--radius-lg);
                box-shadow: var(--glass-shadow-strong);
                color: var(--text-primary);
            }
            
            .toast.success {
                border-left: 3px solid var(--success);
            }
            
            .toast.error {
                border-left: 3px solid var(--error);
            }
            
            .toast.warning {
                border-left: 3px solid var(--warning);
            }
            
            .toast.info {
                border-left: 3px solid var(--info);
            }
            
            .icon {
                flex-shrink: 0;
                width: 20px;
                height: 20px;
                display: inline-flex;
                align-items: center;
                justify-content: center;
            }

            .toast.error .icon {
                color: var(--error);
                font-weight: 600;
            }
            
            .message {
                flex: 1;
                min-width: 0;
                overflow-wrap: anywhere;
                font-size: var(--text-sm);
            }
            
            .close {
                flex-shrink: 0;
                width: 20px;
                height: 20px;
                padding: 0;
                background: none;
                border: none;
                color: var(--text-secondary);
                cursor: pointer;
                transition: color var(--motion-duration-micro);
            }
            
            .close:hover {
                color: var(--text-primary);
            }
            
        `
    ];

    static override properties: PropertyDeclarations = {
        message: { type: String },
        type: { type: String },
        duration: { type: Number },
        closing: { type: Boolean, reflect: true },
    };

    declare message: string;
    declare type: string;
    declare duration: number;
    declare closing: boolean;

    _timeout: ReturnType<typeof setTimeout> | null;

    constructor() {
        super();
        this.message = '';
        this.type = 'info';
        this.duration = 3000;
        this.closing = false;
        this._timeout = null;
    }

    override connectedCallback(): void {
        super.connectedCallback();
        if (this.duration > 0) {
            this._timeout = setTimeout(() => this.close(), this.duration);
        }
    }

    override disconnectedCallback(): void {
        super.disconnectedCallback();
        if (this._timeout) {
            clearTimeout(this._timeout);
        }
    }

    async close(): Promise<void> {
        if (this.closing) return;
        this.closing = true;
        if (this._timeout) clearTimeout(this._timeout);
        await this.updateComplete;
        await waitForPlatformMotion(this);
        this.dispatchEvent(new CustomEvent('close', { bubbles: true, composed: true }));
        this.remove();
    }

    override render(): TemplateResult {
        return html`
            <div class="toast ${this.type}">
                <span class="icon">${this._getIcon()}</span>
                <div class="message">${this.message}</div>
                <button class="close" aria-label=${this.t('close', {}, 'common')} @click=${this.close}>×</button>
            </div>
        `;
    }

    _getIcon(): string {
        const icons: Record<string, string> = {
            success: '✓',
            error: '!',
            warning: '⚠',
            info: 'ℹ',
        };
        return icons[this.type] || icons.info || 'ℹ';
    }
}

customElements.define('glass-toast', GlassToast);

