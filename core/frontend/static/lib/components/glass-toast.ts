import { renderSupportLink } from './support-link.js';
import { html, css, nothing } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, TemplateResult } from 'lit';
import { PlatformElement } from '../platform-element/index.js';
import { notificationMotionStyles } from '../styles/shared/motion.styles.js';
import { waitForPlatformMotion } from '../utils/motion.js';
import './platform-icon.js';

export class GlassToast extends PlatformElement {
    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        notificationMotionStyles,
        css`
            :host {
                display: block;
                flex: none;
                pointer-events: auto;
                inline-size: max-content;
                max-inline-size: min(28rem, 100%);
            }

            .toast {
                display: flex;
                align-items: center;
                gap: var(--space-3);
                padding: var(--space-1) var(--space-1) var(--space-1) var(--space-3);
                background: var(--glass-solid-strong);
                border: 1px solid var(--glass-border-medium);
                border-radius: var(--radius-xl);
                box-shadow: var(--glass-shadow-medium);
                color: var(--text-primary);
            }

            .icon {
                display: grid;
                place-items: center;
                flex: none;
                width: var(--space-8);
                height: var(--space-8);
                border-radius: var(--radius-full);
                color: var(--info);
                background: var(--info-bg);
            }
            .success { color: var(--success); background: var(--success-bg); }
            .warning { color: var(--warning); background: var(--warning-bg); }
            .error { color: var(--error); background: var(--error-bg); }

            .message {
                min-width: 0;
                padding-block: var(--space-2);
                white-space: pre-line;
                overflow-wrap: anywhere;
                font-size: var(--text-sm);
                font-weight: var(--font-medium);
                line-height: 1.4;
            }

            .diagnostic { display: flex; flex-wrap: wrap; gap: var(--space-2); margin-top: var(--space-2); }
            .diagnostic code { flex: 1 0 100%; user-select: all; font-size: var(--text-xs); }
            .diagnostic button, .diagnostic a {
                padding: var(--space-1); border: none; background: transparent; color: var(--text-primary);
                cursor: pointer; font: inherit; text-decoration: underline; text-underline-offset: 0.2em;
            }

            .close {
                flex: none;
                width: var(--control-min-tap-target);
                height: var(--control-min-tap-target);
                background: transparent;
                border-color: transparent;
                border-radius: var(--radius-full);
            }
            .close:focus-visible { outline-offset: calc(-1 * var(--space-1)); }
        `,
    ];

    static override properties: PropertyDeclarations = {
        message: { type: String },
        diagnostic: {attribute: false},
        type: { type: String },
        duration: { type: Number },
        closing: { type: Boolean, reflect: true },
    };

    declare message: string;
    declare diagnostic: string | null;
    declare type: string;
    declare duration: number;
    declare closing: boolean;

    private timer: ReturnType<typeof setTimeout> | null = null;
    private deadline = 0;
    private remaining = 0;
    private visible = false;
    private hovered = false;
    private visibility: IntersectionObserver | null = null;

    constructor() {
        super();
        this.message = '';
        this.type = 'info';
        this.duration = 3000;
        this.closing = false;
    }

    override connectedCallback(): void {
        super.connectedCallback();
        this.closing = false;
        if (this.duration <= 0) return;
        this.remaining = this.duration;
        this.useDomEvent(this.ownerDocument, 'visibilitychange', () => this.updateTimer());
        // Не списываем время, пока карточка за пределами прокручиваемой очереди.
        this.visibility = new IntersectionObserver(entries => {
            this.visible = (entries.at(-1)?.intersectionRatio ?? 0) >= 0.95;
            this.updateTimer();
        }, { threshold: 0.95 });
        this.visibility.observe(this);
    }

    override disconnectedCallback(): void {
        this.visibility?.disconnect();
        this.visibility = null;
        this.visible = this.hovered = false;
        this.stopTimer();
        super.disconnectedCallback();
    }

    private stopTimer(): void {
        if (this.timer === null) return;
        clearTimeout(this.timer);
        this.timer = null;
        this.remaining = Math.max(0, this.deadline - performance.now());
    }

    private updateTimer(): void {
        if (!this.visible || this.hovered || this.matches(':focus-within') || this.ownerDocument.hidden
            || this.closing || !this.isConnected || this.duration <= 0) {
            this.stopTimer();
            return;
        }
        if (this.timer !== null) return;
        this.deadline = performance.now() + this.remaining;
        this.timer = setTimeout(() => void this.close(), this.remaining);
    }

    private onPointer(event: PointerEvent): void {
        this.hovered = event.type === 'pointerenter';
        this.updateTimer();
    }

    async close(): Promise<void> {
        if (this.closing) return;
        this.closing = true;
        this.stopTimer();
        await this.updateComplete;
        await waitForPlatformMotion(this);
        if (!this.isConnected || !this.closing) return;
        this.dispatchEvent(new CustomEvent('close', { bubbles: true, composed: true }));
    }

    override render(): TemplateResult {
        const kind = this.type === 'success' || this.type === 'error' || this.type === 'warning' ? this.type : 'info';
        return html`
            <div class="toast" @pointerenter=${this.onPointer} @pointerleave=${this.onPointer}
                @focusin=${this.updateTimer} @focusout=${this.updateTimer}>
                <span class="icon ${kind}" role="img" aria-label=${this.t(`notice_${kind}`, {}, 'common')}>
                    <platform-icon name=${kind} size="20" aria-hidden="true"></platform-icon>
                </span>
                <div class="message">${this.message}${kind === 'error' && this.diagnostic ? html`
                    <div class="diagnostic">
                        <code>${this.diagnostic}</code>
                        <button type="button" @click=${() => this.diagnostic && this.copyToClipboard(this.diagnostic, {
                            success_i18n_key: 'platform:menu.diagnostic_copied', error_i18n_key: 'platform:menu.diagnostic_copy_failed',
                        })}>${this.t('menu.diagnostic_copy', {}, 'platform')}</button>
                        ${renderSupportLink(this.t('menu.support', {}, 'platform'))}
                    </div>` : nothing}</div>
                <button type="button" class="btn-icon close" aria-label=${this.t('close', {}, 'common')} @click=${this.close}>
                    <platform-icon name="close" size="18" aria-hidden="true"></platform-icon>
                </button>
            </div>
        `;
    }
}

customElements.define('glass-toast', GlassToast);
