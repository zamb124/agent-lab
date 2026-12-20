/**
 * Базовый класс для модальных окон с формой
 * Использует shared form стили (DRY)
 */
import { MOBILE_SHELL_MQ } from '../utils/viewport-breakpoints.js';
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
            .form-footer {
                flex-wrap: wrap;
                align-items: center;
                display: flex;
                gap: var(--space-3);
                justify-content: flex-end;
                width: 100%;
            }
            .form-footer > [role="alert"] {
                flex-basis: 100%;
                font-size: var(--text-sm);
                color: var(--error);
            }
            @media (max-width: 480px) {
                .form-footer { gap: var(--space-2); }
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

    private readonly _compact = window.matchMedia(MOBILE_SHELL_MQ);

    override connectedCallback(): void {
        super.connectedCallback();
        this.useDomEvent(this._compact, 'change', () => this.requestUpdate());
    }

    /** Named actions stay in the footer at every width, including after a resize. */
    protected footerSubmit?(): { label: string; disabled?: boolean; busy?: boolean; busyCancel?: BusyCancel };

    protected override get saveInFooter(): boolean {
        return this.footerSubmit !== undefined || this._compact.matches;
    }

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

    _saveHeaderTitle(): string {
        return this.t('modal.save');
    }

    async _performSave(): Promise<void> {
        if (this.loading) return;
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

    override renderSaveHeaderButton(): TemplateResult {
        if (!this.handleSubmit) return html``;
        return this._renderHeaderSaveIcon({
            onClick: () => void this._performSave(),
            disabled: this.loading,
            title: this.loading
                ? this.t('modal.saving')
                : this._saveHeaderTitle(),
        });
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
                <platform-button variant="primary" ?disabled=${options.busy || options.disabled}
                    ?loading=${options.busy} @click=${options.submit}>
                    ${options.label}
                </platform-button>
            </div>
        `;
    }

    override renderFooter(): TemplateResult {
        if (this.footerSubmit) {
            const action = this.footerSubmit();
            return this.renderSubmitFooter({
                ...action,
                cancelLabel: this.t('form_modal.cancel'),
                busy: this.loading || action.busy === true,
                submit: () => this._performSave(),
            });
        }
        return html`
            <div class="form-footer">
                <platform-button variant="secondary" @click=${this.close}>
                    ${this.t('form_modal.cancel')}
                </platform-button>
                ${this.saveInFooter ? this.renderSaveHeaderButton() : nothing}
            </div>
        `;
    }
}
