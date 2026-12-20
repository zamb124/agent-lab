/**
 * platform-empty-state — единый примитив пустого состояния и загрузки списка.
 *
 * `loading` → каркас строк; `icon`/`title`/`hint` — empty;
 * default-слот — действия (кнопка создания). Появление — motion-токены,
 * уважает prefers-reduced-motion.
 */
import { html, css, nothing } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, TemplateResult } from 'lit';
import { PlatformElement } from '../platform-element/index.js';
import './platform-icon.js';
import './platform-button.js';

/** Repeat a failed read in place. Mutating actions need a separate confirmation. */
export function renderLoadError(title: string, retryLabel: string, onRetry: () => void): TemplateResult {
    return html`
        <platform-empty-state compact icon="alert-circle" title=${title}>
            <platform-button variant="secondary" @click=${onRetry}>${retryLabel}</platform-button>
        </platform-empty-state>
    `;
}

/** Only for an empty collection. Keep existing rows mounted during a refresh. */
export function renderEmptyCollection(
    state: { readonly loading: boolean; readonly error: string | null },
    labels: { icon: string; empty: string; loading: string; failed: string; retry: string },
    onRetry: () => void,
): TemplateResult {
    if (state.loading) return html`<platform-empty-state loading title=${labels.loading}></platform-empty-state>`;
    if (state.error !== null) return renderLoadError(labels.failed, labels.retry, onRetry);
    return html`<platform-empty-state icon=${labels.icon} title=${labels.empty}></platform-empty-state>`;
}

/** A denied read needs an explanation of how to regain access before retrying. */
export function renderAccessDenied(title: string, hint: string, retryLabel: string, onRetry: () => void): TemplateResult {
    return html`
        <platform-empty-state compact icon="lock" title=${title} hint=${hint}>
            <platform-button data-action="retry" variant="secondary" @click=${onRetry}>${retryLabel}</platform-button>
        </platform-empty-state>
    `;
}

export class PlatformEmptyState extends PlatformElement {
    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                display: flex;
                flex-direction: column;
                align-items: center;
                justify-content: center;
                gap: var(--space-3);
                padding: var(--space-8) var(--space-6);
                min-width: 0;
                box-sizing: border-box;
                overflow-wrap: anywhere;
                text-align: center;
            }
            @media (prefers-reduced-motion: no-preference) {
                :host(:not([loading])) {
                    animation: platformMotionFadeIn var(--motion-duration-enter) var(--motion-ease-decelerate);
                }
            }
            :host([compact]) {
                padding: var(--space-4) var(--space-2);
                gap: var(--space-2);
            }
            .rows {
                display: grid;
                gap: var(--space-3);
                width: 100%;
            }
            .row {
                display: grid;
                grid-template-columns: var(--button-height) minmax(0, 1fr);
                gap: var(--space-2) var(--space-3);
                align-items: center;
            }
            .thumbnail {
                grid-row: span 2;
                aspect-ratio: 1;
            }
            .line {
                height: var(--space-2);
                width: 76%;
            }
            .line:last-child { width: 48%; }
            .icon {
                display: grid;
                place-items: center;
                padding: var(--space-3);
                border-radius: var(--radius-lg);
                color: var(--accent);
                background: var(--accent-subtle);
                box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--accent) 12%, transparent);
            }
            :host(:not([compact])) .icon {
                border-radius: var(--radius-xl);
                margin-bottom: var(--space-1);
            }
            :host([compact]) .icon { padding: var(--space-2); }
            .title {
                max-width: min(100%, 32ch);
                text-wrap: balance;
                font-size: var(--text-lg);
                font-weight: var(--font-semibold);
                color: var(--text-primary);
                line-height: var(--leading-normal);
            }
            :host([compact]) .title { font-size: var(--text-sm); }
            .hint {
                font-size: var(--text-sm);
                line-height: var(--leading-relaxed);
                color: var(--text-secondary);
                max-width: min(100%, 42ch);
                text-wrap: pretty;
            }
            @media (max-width: 767px) {
                :host(:not([compact])) {
                    padding-inline: var(--space-4);
                    gap: var(--space-2);
                }
                :host(:not([compact])) .hint { font-size: var(--text-base); }
                .actions { margin-top: var(--space-2); }
            }
            .actions {
                max-width: 100%;
                display: flex;
                align-items: center;
                justify-content: center;
                flex-wrap: wrap;
                gap: var(--space-2);
            }
            :host(:empty) .actions { display: none; }
            @media (max-height: 480px) {
                :host(:not([compact])) {
                    padding-block: var(--space-3);
                }
                :host(:not([compact])) .icon {
                    padding: var(--space-2);
                    margin-bottom: 0;
                }
                .actions { margin-top: 0; }
            }
        `,
    ];

    static override properties: PropertyDeclarations = {
        compact: { type: Boolean, reflect: true },
        icon: { type: String },
        title: { type: String },
        hint: { type: String },
        loading: { type: Boolean, reflect: true },
    };

    declare compact: boolean;
    declare icon: string;
    declare title: string;
    declare hint: string;
    declare loading: boolean;

    constructor() {
        super();
        this.compact = false;
        this.icon = '';
        this.title = '';
        this.hint = '';
        this.loading = false;
    }

    private _row() {
        return html`
            <div class="row">
                <span class="thumbnail motion-skeleton"></span>
                <span class="line motion-skeleton"></span>
                <span class="line motion-skeleton"></span>
            </div>
        `;
    }

    override render(): TemplateResult {
        return html`
            ${this.loading
                ? html`<div class="rows motion-skeleton-group" aria-hidden="true">${this._row()}${this._row()}${this._row()}</div>`
                : this.icon
                  ? html`<span class="icon" aria-hidden="true"><platform-icon name=${this.icon} size=${this.compact ? '18' : '28'}></platform-icon></span>`
                  : nothing}
            ${this.title ? html`<div class="title" role="status">${this.title}</div>` : nothing}
            ${this.hint ? html`<div class="hint">${this.hint}</div>` : nothing}
            ${this.loading ? nothing : html`<div class="actions"><slot></slot></div>`}
        `;
    }
}

customElements.define('platform-empty-state', PlatformEmptyState);
