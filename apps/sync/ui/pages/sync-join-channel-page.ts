/**
 * sync-join-channel-page — вход в канал по ссылке-приглашению (sync.mdc).
 *
 * Только для авторизованных: join требует сессию компании. Preview показывает
 * название канала и компании-владельца; join — мгновенный (member-строка +
 * FGA), после успеха — переход в `/sync/c/{channel_id}`.
 */

import type { OpController } from '@platform/lib/base/use-resource.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import { html, css } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, TemplateResult } from 'lit';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import { pageTitleStyles } from '@platform/lib/styles/shared/page-title.styles.js';
import '@platform/lib/components/glass-card.js';
import '@platform/lib/components/platform-spinner.js';
import '@platform/lib/components/platform-button.js';

export class SyncJoinChannelPage extends PlatformPage {
    static i18nNamespace = 'sync';

    static override properties: PropertyDeclarations = {
        linkToken: { type: String },
    };
    declare linkToken: string;

    static override styles: CSSResultGroup = [
        PlatformPage.styles,
        pageTitleStyles,
        css`
        :host {
            display: flex;
            flex: 1;
            min-height: 0;
            align-items: center;
            justify-content: center;
            padding: var(--space-6);
            box-sizing: border-box;
        }
        .card {
            width: 100%;
            max-width: 420px;
            padding: var(--space-6);
            box-sizing: border-box;
        }
        .card-inner {
            display: flex;
            flex-direction: column;
            gap: var(--space-4);
        }
        h2.title { margin: 0; }
        .muted { color: var(--text-secondary, #888); font-size: var(--font-size-sm, 13px); }
        `,
    ];

    constructor() {
        super();
        this._preview = this.useOp('sync/channel_invite_preview');
        this._join = this.useOp('sync/channel_invite_join');
        this._previewRanFor = null;
    }

    private _preview: OpController;
    private _join: OpController;
    private _previewRanFor: string | null;

    override connectedCallback(): void {
        super.connectedCallback();
        this._maybeLoadPreview();
    }

    override updated(changed: Map<string, unknown>): void {
        super.updated(changed as never);
        if (changed.has('linkToken')) this._maybeLoadPreview();
        this._maybeNavigateAfterJoin();
    }

    _maybeLoadPreview(): void {
        const token = this.linkToken;
        if (!token || this._previewRanFor === token) return;
        this._previewRanFor = token;
        this._preview.run({ link_token: token });
    }

    _joinChannel(): void {
        if (!this.linkToken) return;
        this._join.run({ link_token: this.linkToken });
    }

    _maybeNavigateAfterJoin(): void {
        const data = this._join.lastResult;
        if (!isPlainRecord(data)) return;
        const channelId = typeof data.channel_id === 'string' ? data.channel_id : '';
        if (channelId === '') return;
        if (window.location.pathname === `/sync/c/${channelId}`) return;
        window.location.href = `/sync/c/${channelId}`;
    }

    override render(): TemplateResult {
        if (this._preview.busy && !this._preview.lastResult) {
            return html`<div class="card"><platform-spinner></platform-spinner></div>`;
        }
        if (this._preview.error) {
            return html`
                <div class="card"><div class="card-inner">
                    <h2 class="title">${this.t('join_channel.unavailable_title')}</h2>
                    <div class="muted">${this.t('join_channel.unavailable_hint')}</div>
                </div></div>
            `;
        }
        const data = isPlainRecord(this._preview.lastResult) ? this._preview.lastResult : null;
        const channelName = data && typeof data.channel_name === 'string' ? data.channel_name : '';
        const companyName = data && typeof data.company_name === 'string' ? data.company_name : '';
        const alreadyMember = data ? data.already_member === true : false;
        return html`
            <div class="card"><div class="card-inner">
                <h2 class="title">${this.t('join_channel.title')}</h2>
                <div><strong>${channelName || this.t('join_channel.channel_fallback')}</strong></div>
                ${companyName ? html`<div class="muted">${companyName}</div>` : ''}
                ${this._join.error ? html`<div class="muted">${this.t('join_channel.join_failed')}</div>` : ''}
                <platform-button
                    variant="primary"
                    ?disabled=${this._join.busy}
                    @click=${() => this._joinChannel()}
                >${alreadyMember ? this.t('join_channel.open') : this.t('join_channel.join')}</platform-button>
            </div></div>
        `;
    }
}

customElements.define('sync-join-channel-page', SyncJoinChannelPage);
