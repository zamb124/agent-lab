/**
 * Поддержка через Sync или черновик письма на адрес бренда.
 */
import { renderSupportLink } from '@platform/lib/components/support-link.js';
import { buttonStyles } from '@platform/lib/styles/shared/button.styles.js';
import { resolveDocumentationHref } from '@platform/lib/utils/documentation-url.js';
import { css, html, nothing } from 'lit';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import { marketingPublicContentPageStyles } from '@platform/lib/styles/shared/marketing-section.styles.js';
import { applyPublicDocumentMeta, PublicDocumentMetaSyncController } from '../_helpers/public-document-meta.js';
import '@platform/lib/components/platform-account-deletion.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/fields/platform-field.js';
import { isValidEmail } from '@platform/lib/utils/validators.js';
import { brandSupportEmail } from '@platform/lib/utils/platform-brand.js';
import '../components/landing/landing-header.js';
import '../components/landing/landing-footer.js';
import '../components/cosmic/cosmic-scope.js';
import type {CSSResultGroup, PropertyDeclarations, TemplateResult} from 'lit';

const MAX_SUBJECT = 200;
const MAX_MESSAGE = 12000;
const MAX_MAILTO_HREF = 1950;

export class SupportPage extends PlatformPage {
    static i18nNamespace = 'frontend';

    static override properties: PropertyDeclarations = {
        _replyEmail: { state: true },
        _subject: { state: true },
        _message: { state: true },
        _status: { state: true },
    };
    private readonly signedIn = this.select(s => s.auth.status === 'authenticated' && !!s.auth.activeCompanyId);
    private readonly _localeSel = this.select((s) => s.i18n.locale);
    declare _replyEmail: string;
    declare _subject: string;
    declare _message: string;
    declare _status: { kind: 'idle' | 'error' | 'opening'; i18nKey: string };

    static override styles: CSSResultGroup = [PlatformPage.styles, buttonStyles, ...marketingPublicContentPageStyles, css`
        .marketing-form-actions { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2); }
        .manual summary { cursor: pointer; color: var(--accent); font-size: var(--text-sm); }
        .manual pre {
            -webkit-user-select: text;
            user-select: text;
            white-space: pre-wrap;
            overflow-wrap: anywhere;
            font: inherit;
            background: var(--bg-primary);
            color: var(--text-primary);
            border: 1px solid var(--glass-border-medium);
            border-radius: var(--radius-md);
            padding: var(--space-3);
            max-height: 15rem;
            overflow: auto;
        }
    `];

    constructor() {
        super();
        this._replyEmail = '';
        this._subject = '';
        this._message = '';
        this._status = { kind: 'idle', i18nKey: '' };
        new PublicDocumentMetaSyncController(this, () => this._syncDocumentMeta());
    }

    _syncDocumentMeta() {
        if (typeof window === 'undefined') return;
        const origin = window.location.origin;
        applyPublicDocumentMeta({
            title: this.t('meta.support_title', {}, 'landing'),
            description: this.t('meta.support_description', {}, 'landing'),
            canonicalUrl: `${origin}/support`,
            ogImageUrl: `${origin}/static/frontend/assets/images/main_img.png`,
        });
    }

    private edit(field: '_replyEmail' | '_subject' | '_message', event: CustomEvent<{value: string}>) {
        this[field] = event.detail.value;
        if (this._status.i18nKey) this._status = { kind: 'idle', i18nKey: '' };
    }

    private get bodyText() {
        const email = this._replyEmail.trim();
        const contact = email ? this.t('support_page.mail_line_contact', {email}) : '';
        return [contact, this._message.trim()].filter(Boolean).join('\n\n');
    }

    private copy(text: string) {
        this.copyToClipboard(text, {
            success_i18n_key: 'support_page.copied', error_i18n_key: 'support_page.copy_failed',
        });
    }

    _validate() {
        const subject = this._subject.trim();
        const message = this._message.trim();
        if (!subject) {
            return { i18nKey: 'support_page.err_subject' };
        }
        if (!message) {
            return { i18nKey: 'support_page.err_message' };
        }
        const replyEmail = this._replyEmail.trim();
        if (replyEmail.length > 0 && !isValidEmail(replyEmail)) {
            return { i18nKey: 'support_page.err_reply_email' };
        }
        return null;
    }

    _submit(e: Event) {
        e.preventDefault();
        const supportEmail = brandSupportEmail();
        if (!supportEmail) {
            this._status = { kind: 'error', i18nKey: 'support_page.unavailable' };
            return;
        }
        const err = this._validate();
        if (err) {
            this._status = { kind: 'error', i18nKey: err.i18nKey };
            return;
        }
        const subject = this._subject.trim();
        const message = this._message.trim();
        if (subject.length > MAX_SUBJECT || message.length > MAX_MESSAGE) {
            this._status = { kind: 'error', i18nKey: 'support_page.err_too_long' };
            return;
        }
        const href = `mailto:${supportEmail}?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(this.bodyText)}`;
        if (href.length > MAX_MAILTO_HREF) {
            this._status = { kind: 'error', i18nKey: 'support_page.err_too_long' };
            return;
        }
        this._status = { kind: 'opening', i18nKey: 'support_page.status_opening' };
        window.location.href = href;
    }

    override render(): TemplateResult {
        const status = this._status;
        const statusKey = typeof status.i18nKey === 'string' ? status.i18nKey : '';
        const statusText = statusKey.length > 0 ? this.t(statusKey) : '';
        const supportEmail = brandSupportEmail();
        const draft = this._message.trim() ? [this._subject.trim(), this.bodyText].filter(Boolean).join('\n\n') : '';
        return html`
            <cosmic-scope reading class="marketing-page-container">
                <landing-header></landing-header>
                <section data-cosmic-chapter data-cosmic-hue="196" data-cosmic-label=${this.t('support_page.title')}>
                <div class="marketing-content">
                    <header class="marketing-content-hero">
                        <h1 class="marketing-content-title motion-fade-in">${this.t('support_page.title')}</h1>
                        <p class="marketing-content-lede">${this.t('support_page.lede')}</p>
                        ${renderSupportLink(this.t(this.signedIn.value ? 'support_page.chat' : 'support_page.login_chat'),
                            {className: 'support-chat btn btn-primary', icon: 'message-square'})}
                        <p class="marketing-form-note">${this.t('support_page.audience')}</p>
                    </header>

                    <div class="marketing-content-stack">
                        <section class="marketing-content-panel glass-medium marketing-content-panel-compact">
                            <p class="marketing-content-section-label">${this.t('support_page.email_section_title')}</p>
                            <div class="marketing-contact-row">
                                <div class="marketing-contact-icon" aria-hidden="true">
                                    <platform-icon name="mail" size="20"></platform-icon>
                                </div>
                                <div>
                                    ${supportEmail ? html`
                                        <a class="marketing-contact-link" href="mailto:${supportEmail}">${supportEmail}</a>
                                        <platform-button variant="ghost" icon-only icon="copy" aria-label=${this.t('support_page.copy')}
                                            @click=${() => this.copy(supportEmail)}></platform-button>
                                    ` : html`<span role="status">${this.t('support_page.unavailable')}</span>`}
                                </div>
                            </div>
                        </section>

                        <section class="marketing-content-panel glass-medium">
                            <p class="marketing-content-section-label">${this.t('support_page.form_section_title')}</p>
                            <form class="marketing-form-stack" @submit=${this._submit}>
                                <platform-field
                                    type="string"
                                    input-type="email"
                                    mode="edit"
                                    .label=${this.t('support_page.field_reply_email')}
                                    .value=${this._replyEmail}
                                    @change=${(event: CustomEvent<{value: string}>) => this.edit('_replyEmail', event)}
                                ></platform-field>
                                <platform-field
                                    type="string"
                                    mode="edit"
                                    .label=${this.t('support_page.field_subject') + ' ' + this.t('support_page.required_mark')}
                                    .value=${this._subject}
                                    @change=${(event: CustomEvent<{value: string}>) => this.edit('_subject', event)}
                                ></platform-field>
                                <platform-field
                                    type="text"
                                    mode="edit"
                                    .label=${this.t('support_page.field_message') + ' ' + this.t('support_page.required_mark')}
                                    .value=${this._message}
                                    @change=${(event: CustomEvent<{value: string}>) => this.edit('_message', event)}
                                ></platform-field>
                                <div class="marketing-form-actions">
                                    <platform-button class="open-draft" type="button" variant="primary"
                                        @click=${this._submit} ?disabled=${!supportEmail}>
                                        ${this.t('support_page.submit')}
                                    </platform-button>
                                    <platform-button type="button" class="copy-draft" variant="ghost" icon="copy"
                                        aria-label=${this.t('support_page.copy_draft')} ?disabled=${!draft} @click=${() => this.copy(draft)}>
                                        ${this.t('support_page.copy_draft')}
                                    </platform-button>
                                </div>
                                ${draft ? html`<details class="manual">
                                    <summary>${this.t('support_page.manual_copy')}</summary>
                                    <pre tabindex="0" dir="auto">${draft}</pre>
                                </details>` : nothing}
                                <p
                                    class="marketing-form-status ${status.kind === 'error' ? 'is-error' : ''}"
                                    role="status"
                                    aria-live="polite"
                                >
                                    ${statusText}
                                </p>
                                <p class="marketing-form-note">${this.t('support_page.note_mailto')}</p>
                            </form>
                        </section>
                        <section class="marketing-content-panel glass-medium marketing-content-panel-compact">
                            <platform-account-deletion></platform-account-deletion>
                        </section>
                    </div>

                    <footer class="marketing-content-aside">
                        <a class="marketing-content-aside-link" href=${resolveDocumentationHref('/documentation/scenarios/flows/create-first-agent/', { locale: this._localeSel.value })}>
                            ${this.t('support_page.first_agent')}
                        </a>
                        <a class="marketing-content-aside-link" href=${this._localeSel.value === 'en' ? '/en/#costs' : '/#costs'}>
                            ${this.t('support_page.costs')}
                        </a>
                        <a class="marketing-content-aside-link" href=${resolveDocumentationHref('/documentation/', { locale: this._localeSel.value })}>
                            <platform-icon name="book-open" size="16"></platform-icon>
                            <span>${this.t('support_page.doc_link')}</span>
                        </a>
                    </footer>
                </div>
                </section>
                <landing-footer></landing-footer>
            </cosmic-scope>
        `;
    }
}

customElements.define('support-page', SupportPage);
