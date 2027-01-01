/**
 * Базовый класс для модальных окон с формой
 * Использует shared form стили (DRY)
 */
import { responsiveColumns } from '../styles/shared/grid.styles.js';
import { html, css, nothing } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, TemplateResult } from 'lit';
import { PlatformModal } from './glass-modal.js';
import { formStyles } from '../styles/shared/form.styles.js';
import './platform-button.js';
import { platformConfirm } from './platform-confirm-modal.js';

interface BusyCancel {
    label: string;
    disabled: boolean;
    run: () => void;
}

export class PlatformFormModal extends PlatformModal {
    static override styles: CSSResultGroup = [
        PlatformModal.styles,
        formStyles,
        css`
            :where(.form-grid) {
                display: grid;
                min-width: 0;
                grid-template-columns: minmax(0, 1fr);
                gap: var(--space-4);
            }
            .form-grid[compact] { gap: var(--space-3); }
            .form-grid[paired] {
                ${responsiveColumns('auto-fit', 10, 'rem')}
            }
            .form-footer {
                flex-wrap: wrap;
                align-items: center;
                display: flex;
                gap: var(--space-2);
                justify-content: flex-end;
                width: 100%;
            }
            .form-footer > [role="alert"] {
                flex-basis: 100%;
                font-size: var(--text-sm);
                color: var(--error);
            }
            @media (max-width: 480px) {
                .form-footer > platform-button {
                    display: grid;
                    flex: 1 1 auto;
                }
                .modal-content:has(+ .modal-actions > .form-footer) {
                    padding-block-end: var(--space-3);
                    scroll-padding-block-end: var(--space-3);
                }
                .modal-actions:has(> .form-footer)::before {
                    content: '';
                    position: absolute;
                    inset-inline: 0;
                    bottom: 100%;
                    height: var(--space-5);
                    background: linear-gradient(transparent, var(--bg-elevated) 60%);
                    pointer-events: none;
                }
            }
        `
    ];

    static override get properties(): PropertyDeclarations {
        return {
            loading: { type: Boolean },
            isDirty: { type: Boolean },
            formErrors: { state: true },
        };
    }

    declare loading: boolean;
    declare isDirty: boolean;
    declare formErrors: Record<string, string>;

    _unsavedCloseDialogActive: boolean;

    /** One action in a stable position. A step without a submit action returns null. */
    protected footerSubmit?(): {
        label: string;
        disabled?: boolean;
        busy?: boolean;
        busyCancel?: BusyCancel;
        danger?: boolean;
    } | null;

    constructor() {
        super();
        this.loading = false;
        this.isDirty = false;
        this.formErrors = {};
        this._unsavedCloseDialogActive = false;
    }

    override async close(): Promise<void> {
        await this.closeWithConfirmation();
    }

    /** Dependent actions such as navigation may continue only after discard is confirmed. */
    protected async closeWithConfirmation(): Promise<boolean> {
        if (this._unsavedCloseDialogActive) return false;
        if (this.isDirty) {
            this._unsavedCloseDialogActive = true;
            try {
                const ok = await platformConfirm(this.t('form_modal.unsaved_close'), {
                    title: this.t('form_modal.unsaved_confirm_title'),
                    confirmText: this.t('form_modal.unsaved_confirm_discard'),
                    cancelText: this.t('form_modal.unsaved_confirm_keep'),
                    variant: 'warning',
                    confirmVariant: 'danger',
                });
                if (!ok) return false;
            } finally {
                this._unsavedCloseDialogActive = false;
            }
        }
        super.close();
        return true;
    }

    /**
     * Закрытие модалки после успешного submit без подтверждения dirty-формы.
     * isDirty чистится перед super.close(), который дёрнет dispatch UI_MODAL_CLOSE.
     */
    closeAfterSave(): void {
        this.isDirty = false;
        super.close();
    }

    protected hasDraftText(value: unknown): boolean {
        return typeof value === 'string' && value.trim().length > 0;
    }

    getFormData(): Record<string, FormDataEntryValue> {
        const form = this.shadowRoot?.querySelector('form');
        if (!form) return {};

        const formData = new FormData(form);
        const data: Record<string, FormDataEntryValue> = {};

        for (const [key, value] of formData.entries()) {
            data[key] = value;
        }

        return data;
    }

    validateForm(): Record<string, string> {
        return {};
    }

    /** Forms with a single submit action opt in. Wizards provide their own step actions. */
    handleSubmit?(data: Record<string, FormDataEntryValue>): Promise<void>;

    async _performSave(): Promise<void> {
        if (this.loading) return;
        const action = this.footerSubmit?.();
        if (action === null || action?.disabled || action?.busy) return;
        if (!this.handleSubmit) throw new Error('PlatformFormModal: submit handler required');
        const errors = this.validateForm();
        if (Object.keys(errors).length > 0) {
            this.formErrors = errors;
            return;
        }

        this.formErrors = {};
        this.loading = true;
        try {
            await this.handleSubmit(this.getFormData());
        } finally {
            this.loading = false;
        }
    }

    async _onSubmit(e: SubmitEvent): Promise<void> {
        e.preventDefault();
        await this._performSave();
    }

    resetForm(): void {
        const form = this.shadowRoot?.querySelector('form');
        form?.reset();
        this.formErrors = {};
    }

    fieldError(fieldName: string): string {
        const error = this.formErrors[fieldName];
        return error ? String(error) : '';
    }

    renderFieldError(fieldName: string): TemplateResult | null {
        const error = this.formErrors[fieldName];
        if (!error) return null;
        return html`<div class="form-error">${error}</div>`;
    }

    /** A single primary action for forms that submit from the footer. */
    protected renderSubmitFooter(options: {
        label: string;
        cancelLabel: string;
        busyCancel?: BusyCancel;
        busy: boolean;
        disabled?: boolean;
        danger?: boolean;
        error?: string;
        extra?: TemplateResult;
        submit: () => void | Promise<void>;
    }): TemplateResult {
        const stop = options.busy ? options.busyCancel : undefined;
        return html`
            <div class="form-footer">
                ${options.error ? html`<div role="alert">${options.error}</div>` : nothing}
                ${options.extra}
                <platform-button variant="ghost" ?disabled=${stop ? stop.disabled : options.busy}
                    @click=${stop ? stop.run : this.close}>
                    ${stop ? stop.label : options.cancelLabel}
                </platform-button>
                <platform-button data-form-submit variant="primary" ?danger=${options.danger} ?disabled=${options.busy || options.disabled}
                    ?loading=${options.busy} @click=${options.submit}>
                    ${options.label}
                </platform-button>
            </div>
        `;
    }

    override renderFooter(): TemplateResult {
        const action = this.footerSubmit ? this.footerSubmit() : this.handleSubmit
            ? { label: this.t(this.loading ? 'modal.saving' : 'modal.save') }
            : null;
        const cancelLabel = this.t('form_modal.cancel');
        if (action === null) {
            return html`<div class="form-footer">
                <platform-button variant="ghost" @click=${this.close}>${cancelLabel}</platform-button>
            </div>`;
        }
        return this.renderSubmitFooter({
            ...action,
            cancelLabel,
            busy: this.loading || action.busy === true,
            submit: () => this._performSave(),
        });
    }
}
