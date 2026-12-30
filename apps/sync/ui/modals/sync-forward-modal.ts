/**
 * sync-forward-modal — выбор каналов для пересылки сообщения(й).
 *
 * Открывается через chat_ui.openForward({ message }) или openModal напрямую.
 * Список — все каналы, кроме исключаемого. Подтверждение —
 * useOp('sync/messages_forward').run для каждой пары (target, message).
 */

import type { ControllerFor } from '@platform/lib/base/use-resource.js';
import { html, css } from 'lit';
import type {CSSResultGroup, PropertyDeclarations} from 'lit';
import { PlatformModal } from '@platform/lib/components/glass-modal.js';
import { registerModalKind } from '@platform/lib/utils/modal-registry.js';
import { formStyles } from '@platform/lib/styles/shared/form.styles.js';
import { randomUuid } from '@platform/lib/utils/uuid.js';
import { channelMatchesSearch, resolveChannelTitle, supportIdentity, supportSide } from '../_helpers/sync-id-resolvers.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-icon.js';
import './../components/sync-channel-row.js';
import '@platform/lib/components/fields/platform-field.js';
import '@platform/lib/components/platform-empty-state.js';

export class SyncForwardModal extends PlatformModal {
    static modalKind = 'sync.forward';
    static i18nNamespace = 'sync';

    static override properties: PropertyDeclarations = {
        ...PlatformModal.properties,
        message: { type: Object },
        _selectedIds: { state: true },
        _query: { state: true },
        sending: { state: true },
        failed: { state: true },
    };
    declare message: Record<string, unknown> | null;
    declare _selectedIds: string[];
    declare _query: string;
    private declare sending: boolean;
    private declare failed: boolean;
    private readonly account = this.select(s => s.auth);
    private readonly attempts = new Map<string, string>();
    private readonly delivered = new Set<string>();

    static override styles: CSSResultGroup = [
        ...(PlatformModal.styles ? [PlatformModal.styles] : []),
        formStyles,
        css`
            .list {
                max-height: 360px;
                overflow-y: auto;
                margin-top: var(--space-3);
                display: flex;
                flex-direction: column;
                gap: var(--space-2);
            }
            .form-item { text-align: start; font: inherit; color: inherit; }
            .form-item:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; }
            .audience { display: grid; gap: var(--space-1); overflow-wrap: anywhere; }
            [role=alert] { color: var(--error); }
            .form-item-content {
                flex: 1;
                min-width: 0;
            }
            .form-actions {
                flex-wrap: wrap;
            }
        `,
    ];
    private _channels: ControllerFor<'sync/channels'>;
    private _forward: ControllerFor<'sync/messages_forward'>;
    private _chatUi: ControllerFor<'sync/chat_ui'>;

    constructor() {
        super();
        this.message = null;
        this.sending = false;
        this.failed = false;
        this._selectedIds = [];
        this._query = '';
        this._channels = this.useResource('sync/channels');
        this._forward = this.useOp('sync/messages_forward');
        this._chatUi = this.useSlice('sync/chat_ui');
    }

    _excludeId() {
        if (!this.message || typeof this.message !== 'object') return '';
        if (typeof this.message.channel_id === 'string') return this.message.channel_id;
        return '';
    }

    private destinations() {
        const exclude = this._excludeId();
        const auth = this.account.value;
        return this._channels.items.filter(channel => channel.channel_id !== exclude && (
            channel.type !== 'support' || supportSide(supportIdentity(channel),
                auth.activeCompanyId, auth.user?.user_id) === 'customer'
        ));
    }

    _toggle(channelId: string) {
        if (this._selectedIds.includes(channelId)) {
            this._selectedIds = this._selectedIds.filter((x: string) => x !== channelId);
        } else {
            this._selectedIds = [...this._selectedIds, channelId];
        }
    }

    async _onConfirm() {
        if (this.sending || !this.message || !this._selectedIds.length) return;
        const messages = Array.isArray(this.message.batch_message_ids)
            ? this.message.batch_message_ids : [this.message.message_id];
        const from = this._excludeId();
        const actor = this.account.value.user?.user_id;
        const company = this.account.value.activeCompanyId;
        if (!actor || !company || !from || !messages.length) return;
        this.sending = true;
        this.failed = false;
        try {
            for (const to of this._selectedIds) {
                for (const message of messages) {
                    if (!this.isConnected || this.account.value.user?.user_id !== actor
                        || this.account.value.activeCompanyId !== company || typeof message !== 'string'
                        || !this.destinations().some(channel => channel.channel_id === to)) {
                        this.failed = true;
                        return;
                    }
                    const key = JSON.stringify([actor, company, from, message, to]);
                    if (this.delivered.has(key)) continue;
                    const local_id = this.attempts.get(key) ?? randomUuid();
                    this.attempts.set(key, local_id);
                    const sent = await this._forward.run({
                        from_channel_id: from, message_id: message, to_channel_id: to, local_id,
                    });
                    if (!sent || sent.channel_id !== to || sent.local_id !== local_id) {
                        this.failed = true;
                        return;
                    }
                    this.delivered.add(key);
                }
            }
            this._chatUi.closeForward(null);
            this.close();
        } finally {
            this.sending = false;
        }
    }

    override renderHeader() {
        return this.t('chat_view.forward_modal_title');
    }

    override renderBody() {
        const eligible = this.destinations();
        const channels = eligible.filter(c => channelMatchesSearch(c, this._query, this.t('support.title')));
        const selected = eligible.filter(c => this._selectedIds.includes(c.channel_id));
        const stale = selected.length !== this._selectedIds.length;
        return html`
            <platform-field
                type="string"
                mode="edit"
                label=""
                placeholder=${this.t('sidebar.direct_search_placeholder')}
                .value=${this._query}
                @change=${(e: CustomEvent<{ value?: unknown }>) => {
                    if (!e.detail || typeof e.detail.value !== 'string') {
                        throw new Error('sync forward: query expects detail.value string');
                    }
                    this._query = e.detail.value;
                }}
            ></platform-field>
            ${selected.map(c => {
                const support = supportIdentity(c);
                return support ? html`<p class="audience"><strong><bdi>${support.title}</bdi></strong>
                    ${this.t(support.audienceKey)}</p>` : null;
            })}
            ${stale ? html`<div role="alert">${this.t('support.unavailable')}
                <platform-button variant="ghost" @click=${() => { this._selectedIds = []; }}>${this.t('chat_view.cancel')}</platform-button>
            </div>` : this.failed ? html`<p role="alert">${this.t('chat_view.forward_incomplete', {count: this.delivered.size})}</p>` : null}
            ${channels.length === 0
                ? html`<platform-empty-state icon="forward" title=${this.t('chat_view.no_other_channels')}></platform-empty-state>`
                : html`<div class="list">
                    ${channels.map((c: Record<string, unknown>) => {
                        const channelId = typeof c.channel_id === 'string' ? c.channel_id : '';
                        return html`
                        <button type="button" aria-pressed=${this._selectedIds.includes(channelId) ? 'true' : 'false'}
                            aria-label=${resolveChannelTitle(c)} ?disabled=${this.sending}
                            class=${this._selectedIds.includes(channelId) ? 'form-item selected' : 'form-item'}
                            @click=${() => this._toggle(channelId)}
                        >
                            <div class="form-checkbox">
                                ${this._selectedIds.includes(channelId) ? html`<platform-icon name="check" size="12"></platform-icon>` : ''}
                            </div>
                            <div class="form-item-content">
                                <sync-channel-row pick-mode .channel=${c}></sync-channel-row>
                            </div>
                        </button>
                    `;
                    })}
                </div>`}
        `;
    }

    override renderFooter() {
        return html`
            <div class="form-actions">
                <platform-button variant="secondary" @click=${() => this.close()}>${this.t('chat_view.cancel')}</platform-button>
                <platform-button variant="primary" @click=${this._onConfirm} ?disabled=${this.sending || !this._selectedIds.length
                    || this._selectedIds.some(id => !this.destinations().some(channel => channel.channel_id === id))}>
                    ${this.t('chat_view.forward')}
                </platform-button>
            </div>
        `;
    }
}

customElements.define('sync-forward-modal', SyncForwardModal);
registerModalKind(SyncForwardModal.modalKind, 'sync-forward-modal');
