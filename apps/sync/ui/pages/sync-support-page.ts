import { css, html } from 'lit';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-spinner.js';
import { companySelectionUrl } from '@platform/lib/utils/company-host-guard.js';
import { brandSupportEmail } from '@platform/lib/utils/platform-brand.js';
import { buildFrontendPublicPath, loginEntryUrl, publicSupportPath } from '@platform/lib/utils/build-service-entry-url.js';
import { supportSearch } from '@platform/lib/utils/linked-objects.js';
import { supportIdentity, supportSide } from '../_helpers/sync-id-resolvers.js';

export class SyncSupportPage extends PlatformPage {
    static i18nNamespace = 'sync';
    static override styles = [PlatformPage.styles, css`
        :host { display: grid; place-content: center; gap: var(--space-3); padding: var(--space-4); text-align: center; }
        .destination { display: grid; justify-items: center; gap: var(--space-3); max-width: 26rem; }
        .destination p { margin: 0; overflow-wrap: anywhere; }
        .address { color: var(--text-secondary); overflow-wrap: anywhere; }
    `];
    private readonly channels = this.useResource('sync/channels');
    private readonly resolve = this.useOp('sync/support_resolve');
    private readonly personal = this.select(s => new URLSearchParams(s.router.search).get('private') === '1');
    private readonly source = this.select(s => new URLSearchParams(s.router.search).get('from'));
    private readonly topic = this.select(s => new URLSearchParams(s.router.search).get('topic'));
    private readonly locale = this.select(s => s.i18n.locale);
    private readonly account = this.select(s => s.auth);

    override connectedCallback(): void {
        super.connectedCallback();
        void this.openChat();
    }

    private async openChat(): Promise<void> {
        if (this.resolve.busy) return;
        const id = this.account.value.activeCompanyId;
        const user = this.account.value.user?.user_id;
        const personal = this.personal.value;
        const source = this.source.value;
        const topic = this.topic.value;
        if (!id || !user) return;
        const channel = await this.resolve.run({private: personal});
        if (!this.isConnected || !channel?.channel_id || id !== this.account.value.activeCompanyId
            || user !== this.account.value.user?.user_id || source !== this.source.value || topic !== this.topic.value
            || personal !== this.personal.value || personal !== !!channel.support_requester_id
            || supportSide(supportIdentity(channel), id, user) !== 'customer') return;
        this.channels.load();
        this.navigate('channel', { channelId: channel.channel_id }, { replace: true, search: supportSearch(source, false, topic) });
    }

    override render() {
        const auth = this.account.value;
        const login = !auth.user?.user_id || auth.status !== 'authenticated';
        const setup = login || !auth.activeCompanyId;
        if (!setup && this.resolve.busy) return html`<platform-spinner></platform-spinner>`;
        const path = '/sync/support' + supportSearch(this.source.value, this.personal.value, this.topic.value);
        const email = brandSupportEmail();
        return html`<div class="destination">
            <platform-icon name="help" size="32"></platform-icon>
            ${setup ? html`
                <p role="status">${this.t(login ? 'support.no_account' : 'support.no_workspace')}</p>
                <a class="btn btn-primary resume" href=${login ? loginEntryUrl(path) : companySelectionUrl(path)}>
                    ${this.t(login ? 'support.sign_in' : 'support.pick_company')}</a>` : html`
                <p role="alert">${this.t('menu.support_failed', null, 'platform')}</p>
                <platform-button @click=${this.openChat}>${this.t('support.retry')}</platform-button>`}
            <a class="btn btn-secondary help" href=${buildFrontendPublicPath(publicSupportPath(this.locale.value))}>${this.t('support.by_email')}</a>
            ${email ? html`<a class="address" href="mailto:${email}">${email}</a>` : null}
            ${setup ? null : html`<platform-button variant="ghost" @click=${() => this.navigate('shell')}>
                ${this.t('sidebar.section_chats')}</platform-button>`}
        </div>`;
    }
}

customElements.define('sync-support-page', SyncSupportPage);
