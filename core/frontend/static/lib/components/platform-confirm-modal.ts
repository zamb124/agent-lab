/**
 * PlatformConfirmModal — диалог подтверждения (glass-стек платформы).
 *
 * Кнопки футера — одна строка; ширина панели `fit-content` до `min(96vw, 720px)`,
 * чтобы длинные подписи не обрезались. Перекрывает `width: 90%` и `max-width` sm
 * у `glass-modal`. Если после этого ряд не влезает во вьюпорт — горизонтальный
 * скролл у `.modal-actions`.
 *
 * Режимы:
 * - Две кнопки: Promise<boolean>
 * - Три кнопки (extraText): Promise<'confirm'|'cancel'|'extra'>
 * - Только OK (hideCancel): Promise<void> при подтверждении; при закрытии без OK — undefined
 */
import { html, css } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, TemplateResult } from 'lit';
import { PlatformModal } from './glass-modal.js';
import { buttonStyles } from '../styles/shared/button.styles.js';
import './platform-icon.js';
import './fields/platform-field.js';

export class PlatformConfirmModal extends PlatformModal {
    static i18nNamespace = 'platform';

    static override styles: CSSResultGroup = [
        PlatformModal.styles,
        buttonStyles,
        css`
            :host .fullscreen-btn {
                display: none !important;
            }

            .modal.platform-confirm-panel.modal.sm,
            .modal.platform-confirm-panel.modal.md,
            .modal.platform-confirm-panel.modal.lg,
            .modal.platform-confirm-panel.modal.xl {
                width: var(--confirm-width, fit-content);
                max-width: min(96vw, 720px);
                min-width: 0;
            }

            .platform-confirm-panel.with-input {
                --confirm-width: min(440px, calc(100vw - 2 * var(--space-4)));
            }
            .platform-confirm-panel.with-input .modal-message {
                margin-bottom: var(--space-4);
            }

            .modal.platform-confirm-panel .modal-header,
            .modal.platform-confirm-panel .modal-content {
                min-width: 0;
            }

            .confirm-header-leading {
                display: flex;
                align-items: center;
                gap: var(--space-3);
                flex: 1;
                min-width: 0;
            }

            .modal-icon {
                flex-shrink: 0;
                width: 40px;
                height: 40px;
                display: flex;
                align-items: center;
                justify-content: center;
                border-radius: var(--radius-lg);
                background: var(--glass-tint-medium);
            }

            .modal-icon.warning {
                color: var(--warning);
            }

            .modal-icon.danger {
                color: var(--error);
            }

            .modal-icon.info {
                color: var(--accent);
            }

            .confirm-title-block {
                flex: 1;
                min-width: 0;
            }

            .confirm-title-block .modal-title {
                white-space: normal;
                overflow: visible;
                text-overflow: unset;
                font-size: var(--text-lg);
                line-height: 1.3;
            }

            .modal-subtitle {
                margin-top: var(--space-1);
                font-size: var(--text-sm);
                color: var(--text-tertiary);
                line-height: 1.4;
            }

            .modal-message {
                font-size: var(--text-base);
                color: var(--text-secondary);
                line-height: 1.5;
            }

            .platform-confirm-panel.with-review {
                --confirm-width: min(560px, calc(100vw - 2 * var(--space-4)));
            }
            .with-review .confirm-actions {
                flex-wrap: wrap;
                min-width: 0;
            }
            .with-review .confirm-actions .btn {
                white-space: normal;
                height: auto;
                min-height: var(--control-height);
            }
            .review {
                margin-block-start: var(--space-4);
                overflow-wrap: anywhere;
                font-size: var(--text-sm);
            }
            .review details {
                padding-block: var(--space-3);
                border-top: 1px solid var(--border-default);
            }
            .review summary {
                cursor: pointer;
                font-weight: var(--font-semibold);
            }
            .review .description {
                display: block;
                margin-block-start: var(--space-1);
                color: var(--text-secondary);
                font-weight: normal;
                white-space: pre-line;
                line-height: 1.5;
            }
            .review pre {
                margin: var(--space-2) 0 0;
                padding: var(--space-2) var(--space-3);
                background: var(--bg-secondary);
                border-radius: var(--radius-md);
                border-inline-start: 3px solid var(--success);
                white-space: pre-wrap;
                font: var(--text-sm)/1.5 var(--font-mono);
            }
            .review .before { border-color: var(--error); }

            .modal-actions,
            .modal.fullscreen .modal-actions {
                flex-direction: row;
                flex-wrap: nowrap;
                overflow-x: auto;
                -webkit-overflow-scrolling: touch;
            }

            .confirm-actions {
                display: flex;
                flex-direction: row;
                flex-wrap: nowrap;
                gap: var(--space-3);
                justify-content: flex-end;
                align-items: center;
                width: 100%;
                min-width: min-content;
            }

            .confirm-actions .btn {
                flex-shrink: 0;
            }

            .modal-actions .confirm-actions {
                margin: 0;
            }
        `,
    ];

    static override properties: PropertyDeclarations = {
        ...PlatformModal.properties,
        title: { type: String },
        subtitle: { type: String },
        message: { type: String },
        changes: { attribute: false },
        variant: { type: String },
        confirmText: { type: String },
        cancelText: { type: String },
        confirmVariant: { type: String },
        extraText: { type: String },
        extraVariant: { type: String },
        hideCancel: { type: Boolean, attribute: 'hide-cancel' },
        /** Режим prompt: метка поля; непустая включает input, confirm → Promise<string>. */
        inputLabel: { type: String },
        inputValue: { type: String },
        inputPlaceholder: { type: String },
    };

    declare subtitle: string;
    declare message: string;
    declare changes: readonly ConfirmChange[];
    declare variant: string;
    declare confirmText: string;
    declare cancelText: string;
    declare confirmVariant: string;
    declare extraText: string;
    declare extraVariant: string;
    declare hideCancel: boolean;
    declare inputLabel: string;
    declare inputValue: string;
    declare inputPlaceholder: string;

    _resolvePromise: ((v: boolean | string | undefined) => void) | null;

    constructor() {
        super();
        this._resolvePromise = null;
        this._resetDefaults();
    }

    /**
     * Дефолты синглтона: пустые строки резолвятся в i18n на рендере —
     * никакого зашитого языка в компоненте. Вызывается и из конструктора,
     * и из confirm(): синглтон платформы не должен наследовать тексты,
     * вариант и опасность предыдущего диалога (до сброса cancel из
     * wiki delete утекал в следующее подтверждение любого экрана).
     */
    _resetDefaults(): void {
        this.size = 'sm';
        this.title = '';
        this.subtitle = '';
        this.message = '';
        this.changes = [];
        this.variant = 'warning';
        this.confirmText = '';
        this.cancelText = '';
        this.confirmVariant = 'primary';
        this.extraText = '';
        this.extraVariant = 'danger';
        this.hideCancel = false;
        this.inputLabel = '';
        this.inputValue = '';
        this.inputPlaceholder = '';
    }

    _effectiveTitle(): string {
        return this.title.length > 0 ? this.title : this.t('confirm_modal.title');
    }

    _effectiveMessage(): string {
        return this.message.length > 0 ? this.message : this.t('confirm_modal.message');
    }

    _effectiveConfirmText(): string {
        return this.confirmText.length > 0 ? this.confirmText : this.t('confirm_modal.confirm');
    }

    _effectiveCancelText(): string {
        return this.cancelText.length > 0 ? this.cancelText : this.t('confirm_modal.cancel');
    }

    _getIconName(): string {
        switch (this.variant) {
            case 'danger':
                return 'notification-error';
            case 'info':
                return 'notification-info';
            case 'warning':
            default:
                return 'notification-warning';
        }
    }

    /**
     * @param {Record<string, unknown>} options
     * @returns {Promise<boolean|string|void>}
     */
    async confirm(options: ConfirmModalOptions = {}): Promise<boolean | string | undefined> {
        // Полный сброс синглтона к дефолтам — options без текста, варианта
        // или inputLabel не наследуют ничего от предыдущего вызова.
        const { signal, ...presentation } = options;
        if (signal?.aborted || (this._resolvePromise && options.changes?.length)) return undefined;
        this._settle(undefined);
        this._resetDefaults();
        Object.assign(this, presentation);
        this.closing = false;
        this.open = true;
        return new Promise((resolve) => {
            const cancel = () => this.close();
            signal?.addEventListener('abort', cancel, { once: true });
            this._resolvePromise = value => {
                signal?.removeEventListener('abort', cancel);
                resolve(value);
            };
        });
    }

    /** Модалка без стека (`getOrCreatePlatformConfirmModal`): только `open`, без `UI_MODAL_CLOSE`. */
    _closeDetached(): void {
        void this.requestPlatformClose().then(() => {
            if (!this.open) this.changes = [];
            this.closing = false;
            this.requestUpdate();
        });
    }

    _settle(value: boolean | string | undefined): void {
        if (!this._resolvePromise) {
            return;
        }
        const fn = this._resolvePromise;
        this._resolvePromise = null;
        fn(value);
    }

    override close(): void {
        if (this.open && this._resolvePromise) {
            this.emit('cancel');
            if (this.inputLabel || this.hideCancel) {
                this._settle(undefined);
            } else if (this.extraText) {
                this._settle('cancel');
            } else {
                this._settle(false);
            }
        }
        if (this._modalId) {
            super.close();
        } else {
            this._closeDetached();
        }
    }

    waitForConfirm(): Promise<boolean | string | undefined> {
        return new Promise((resolve) => {
            this._resolvePromise = resolve;
        });
    }

    _onConfirm(): void {
        if (!this._resolvePromise) {
            if (this._modalId) {
                super.close();
            } else {
                this._closeDetached();
            }
            return;
        }
        this.emit('confirm');
        if (this.inputLabel) {
            this._settle(this.inputValue);
        } else if (this.extraText) {
            this._settle('confirm');
        } else if (this.hideCancel) {
            this._settle(undefined);
        } else {
            this._settle(true);
        }
        if (this._modalId) {
            super.close();
        } else {
            this._closeDetached();
        }
    }

    _onCancel(): void {
        if (!this._resolvePromise) {
            if (this._modalId) {
                super.close();
            } else {
                this._closeDetached();
            }
            return;
        }
        this.emit('cancel');
        if (this.inputLabel) {
            this._settle(undefined);
        } else if (this.extraText) {
            this._settle('cancel');
        } else {
            this._settle(false);
        }
        if (this._modalId) {
            super.close();
        } else {
            this._closeDetached();
        }
    }

    _onExtra(): void {
        if (!this._resolvePromise) {
            if (this._modalId) {
                super.close();
            } else {
                this._closeDetached();
            }
            return;
        }
        this.emit('extra');
        this._settle('extra');
        if (this._modalId) {
            super.close();
        } else {
            this._closeDetached();
        }
    }

    override render(): TemplateResult {
        const modalClasses = [
            'modal',
            'platform-confirm-panel',
            this.inputLabel ? 'with-input' : '',
            this.changes.length ? 'with-review' : '',
            this.size,
            this._isFullscreen ? 'fullscreen' : '',
            this._isDragging ? 'dragging' : '',
            this.open && !this.closing && this._panelEnterActive ? 'panel-enter-active' : '',
        ]
            .filter(Boolean)
            .join(' ');

        const confirmClass =
            this.confirmVariant === 'danger' ? 'btn-danger' : 'btn-primary';
        const extraClass = this.extraVariant === 'danger' ? 'btn-danger' : 'btn-secondary';

        return html`
            <div class="modal-overlay" @click=${this._handleOverlayClick}>
                <div class="modal-scrim" aria-hidden="true" @click=${() => this.close()}></div>
                <div
                    class="${modalClasses}"
                    style="${this._getModalStyle()}"
                    @animationend=${this._handlePanelEnterAnimationEnd}
                    @click=${(e: Event) => e.stopPropagation()}
                    role="dialog"
                    aria-modal="true"
                    aria-labelledby="confirm-modal-title"
                >
                    <div class="modal-header confirm-modal-header" @mousedown=${this._handleMouseDown}>
                        <div class="confirm-header-leading">
                            <div class="modal-icon ${this.variant}">
                                <platform-icon name="${this._getIconName()}" size="24"></platform-icon>
                            </div>
                            <div class="confirm-title-block">
                                <h2 class="modal-title confirm-title" id="confirm-modal-title">${this._effectiveTitle()}</h2>
                                ${this.subtitle
                                    ? html`<div class="modal-subtitle">${this.subtitle}</div>`
                                    : ''}
                            </div>
                        </div>
                        <div class="header-buttons">
                            <button
                                class="header-btn fullscreen-btn"
                                @click=${this.toggleFullscreen}
                                title="${this._isFullscreen ? 'Свернуть' : 'На весь экран'}"
                                tabindex="-1"
                                aria-hidden="true"
                            >
                                <platform-icon
                                    name="${this._isFullscreen ? 'minimize' : 'maximize'}"
                                    size="16"
                                ></platform-icon>
                            </button>
                            <button class="header-btn" @click=${() => this.close()} title="Закрыть" type="button">
                                <platform-icon name="close" size="16"></platform-icon>
                            </button>
                        </div>
                    </div>

                    <div class="modal-content">
                        <div class="modal-message">${this._effectiveMessage()}</div>
                        ${this.changes.length ? html`
                            <div class="review">
                                ${this.changes.map(change => html`
                                    <details ?open=${this.changes.length === 1 && !change.description}>
                                        <summary>
                                            ${change.label}
                                            ${change.description ? html`<span class="description">${change.description}</span>` : ''}
                                        </summary>
                                        ${change.before !== undefined ? html`<pre class="before" dir="ltr">− ${change.before}</pre>` : ''}
                                        ${change.after !== undefined ? html`<pre dir="ltr">+ ${change.after}</pre>` : ''}
                                    </details>
                                `)}
                            </div>` : ''}
                        ${this.inputLabel
                            ? html`
                                  <platform-field
                                      type="string"
                                      mode="edit"
                                      .label=${this.inputLabel}
                                      .value=${this.inputValue}
                                      .placeholder=${this.inputPlaceholder}
                                      @keydown=${(e: KeyboardEvent) => {
                                          if (e.key === 'Enter' && !e.isComposing) {
                                              e.preventDefault();
                                              this._onConfirm();
                                          }
                                      }}
                                      @input=${(e: InputEvent) => {
                                          this.inputValue = inputText(e);
                                      }}
                                  ></platform-field>
                              `
                            : ''}
                    </div>

                    <div class="modal-actions">
                        <div class="confirm-actions">
                            ${this.extraText
                                ? html`
                                      <button
                                          type="button"
                                          class="btn ${extraClass}"
                                          @click=${this._onExtra}
                                      >
                                          ${this.extraText}
                                      </button>
                                  `
                                : ''}
                            ${this.hideCancel
                                ? ''
                                : html`
                                      <button
                                          type="button"
                                          class="btn btn-secondary"
                                          @click=${this._onCancel}
                                      >
                                          ${this._effectiveCancelText()}
                                      </button>
                                  `}
                            <button type="button" class="btn ${confirmClass}" @click=${this._onConfirm}>
                                ${this._effectiveConfirmText()}
                            </button>
                        </div>
                    </div>
                </div>
            </div>
        `;
    }
}

customElements.define('platform-confirm-modal', PlatformConfirmModal);

export interface ConfirmChange {
    label: string;
    description?: string;
    before?: string;
    after?: string;
}

export interface ConfirmModalOptions {
    changes?: readonly ConfirmChange[];
    signal?: AbortSignal;
    title?: string;
    subtitle?: string;
    variant?: string;
    confirmText?: string;
    cancelText?: string;
    confirmVariant?: string;
    extraText?: string;
    extraVariant?: string;
    hideCancel?: boolean;
    inputLabel?: string;
    inputValue?: string;
    inputPlaceholder?: string;
    [key: string]: unknown;
}

function inputText(event: Event): string {
    const target = event.composedPath()[0];
    if (!(target instanceof HTMLInputElement) && !(target instanceof HTMLTextAreaElement)) {
        throw new Error('platform-confirm-modal: input target must be an input');
    }
    return target.value;
}

function confirmModalElement(node: Element | null): PlatformConfirmModal | null {
    if (node === null) return null;
    if (!(node instanceof PlatformConfirmModal)) {
        throw new Error('platform-confirm-modal: existing element is not PlatformConfirmModal');
    }
    return node;
}

function getOrCreatePlatformConfirmModal(): PlatformConfirmModal {
    const existing = confirmModalElement(document.querySelector('platform-confirm-modal'));
    if (existing !== null) return existing;
    const created = document.createElement('platform-confirm-modal');
    if (!(created instanceof PlatformConfirmModal)) {
        throw new Error('platform-confirm-modal: custom element is not registered');
    }
    document.body.appendChild(created);
    return created;
}

/**
 * Хелпер: две кнопки → Promise<boolean>; три (extraText) → Promise<'confirm'|'cancel'|'extra'>; только OK → Promise<void>.
 */
export async function platformConfirm(message: string, options: ConfirmModalOptions = {}): Promise<boolean | string | undefined> {
    if (typeof message !== 'string') {
        throw new TypeError(
            `platformConfirm: message must be a string, got ${typeof message}`,
        );
    }
    if (options === null || typeof options !== 'object' || Array.isArray(options)) {
        throw new TypeError(
            `platformConfirm: options must be a plain object, got ${typeof options}`,
        );
    }
    const modal = getOrCreatePlatformConfirmModal();
    return modal.confirm({ message, ...options });
}

/**
 * Хелпер ввода текста: Promise<string|undefined> — undefined при отмене.
 * options.inputLabel — метка поля (обязательна), inputValue, inputPlaceholder.
 */
export async function platformPrompt(message: string, options: ConfirmModalOptions = {}): Promise<string | undefined> {
    if (!options || typeof options.inputLabel !== 'string' || !options.inputLabel) {
        throw new TypeError('platformPrompt: options.inputLabel required (non-empty string)');
    }
    const modal = getOrCreatePlatformConfirmModal();
    const result = await modal.confirm({ message, variant: 'info', ...options });
    return typeof result === 'string' ? result : undefined;
}

export { platformConfirm as confirm };
