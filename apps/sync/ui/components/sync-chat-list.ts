import '@platform/lib/components/layout/page-header.js';
/**
 * sync-chat-list — единый компонент списка чатов Sync.
 *
 * Содержит:
 *   - поиск + scope-переключатель (groups/direct);
 *   - действия: adhoc call (phone-plus), STT defaults (`sync.namespace_settings` → `default`);
 *   - секция «Чаты» (`sidebar.section_chats`) с кнопкой «+» (создание канала);
 *   - объединённый список каналов и DM-партнёров через `sync-channel-row` /
 *     `sync-direct-member-row` (типизация, time, last-message, typing badge —
 *     внутри строк).
 *
 * Namespace switcher отсутствует: Sync показывает все membership-каналы
 * компании. Новые каналы / adhoc → company workspace `default`.
 *
 * Используется:
 *   1. `<sync-sidebar>` (desktop / >=768px) — в слотах `header` / default
 *      `<platform-service-sidebar>`.
 *   2. `<sync-shell-page>` (mobile / <=767px) — как основной контент главной
 *      страницы `/sync`.
 *
 * Атрибут `mode`:
 *   - `'sidebar'` (default): компактные отступы под `<platform-service-sidebar>`.
 *   - `'page'`: полноэкранный мобильный режим.
 */

import '@platform/lib/components/platform-modal-search-field.js';
import type { OpController, ResourceController, ControllerFor } from '@platform/lib/base/use-resource.js';
import { html, css } from 'lit';
import type {CSSResultGroup, PropertyDeclarations, TemplateResult} from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import {
    sidebarNavItemStyles,
    sidebarSectionStyles,
} from '@platform/lib/styles/shared/sidebar.styles.js';
import { resolveDisplayName } from '../_helpers/sync-id-resolvers.js';
import '@platform/lib/components/platform-icon.js';
import './sync-channel-row.js';
import './sync-direct-member-row.js';
import '@platform/lib/components/platform-empty-state.js';

const DEFAULT_NAMESPACE = 'default';

export class SyncChatList extends PlatformElement {
    static i18nNamespace = 'sync';

    static override properties: PropertyDeclarations = {
        mode: { type: String, reflect: true },
    };
    declare mode: string;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        sidebarNavItemStyles,
        sidebarSectionStyles,
        css`
            :host {
                display: flex;
                flex-direction: column;
                width: 100%;
                min-width: 0;
                box-sizing: border-box;
                --sidebar-nav-inline: var(--space-1);
            }

            :host([mode='sidebar']) {
                flex: 1;
                min-height: 0;
                overflow: hidden;
            }

            :host([mode='page']) {
                flex: 1;
                min-height: 0;
                height: 100%;
                overflow: hidden;
                --sidebar-nav-inline: var(--space-3);
            }

            .header {
                display: flex;
                flex-direction: column;
                width: 100%;
                box-sizing: border-box;
                gap: var(--space-2);
                background: transparent;
                padding-bottom: var(--space-2);
                margin-bottom: var(--space-2);
                flex-shrink: 0;
            }

            :host([mode='page']) .header {
                padding: var(--island-page-inset);
                gap: 0;
                border-bottom: 1px solid var(--border-subtle);
            }

            .header-actions {
                display: flex;
                align-items: center;
                justify-content: flex-end;
                gap: var(--space-1);
                padding: 0 var(--space-1);
            }

            .header-action-btn {
                display: inline-flex;
                align-items: center;
                justify-content: center;
                width: 36px;
                height: 36px;
                padding: 0;
                border: 1px solid var(--border-subtle);
                border-radius: var(--radius-full);
                background: var(--glass-tint-subtle);
                color: var(--text-secondary);
                cursor: pointer;
                transition: background var(--motion-duration-micro), color var(--motion-duration-micro), border-color var(--motion-duration-micro);
            }
            .header-action-btn:hover {
                color: var(--accent);
                border-color: var(--accent);
                background: var(--accent-subtle);
            }
            .header-action-btn:disabled {
                opacity: 0.5;
                cursor: not-allowed;
            }

            .search-scope {
                display: inline-flex;
                flex-shrink: 0;
                align-items: center;
                gap: 0;
                padding: 2px;
                margin-left: 2px;
                border-radius: var(--radius-full);
                background: color-mix(in srgb, var(--glass-tint-medium) 65%, transparent);
            }
            .search-scope-btn {
                display: inline-flex;
                align-items: center;
                justify-content: center;
                width: 26px;
                height: 26px;
                padding: 0;
                border: none;
                border-radius: var(--radius-full);
                background: transparent;
                color: var(--text-tertiary);
                cursor: pointer;
                transition: color var(--motion-duration-micro);
            }
            .search-scope-btn:hover { color: var(--text-secondary); background: var(--glass-tint-medium); }
            .search-scope-btn.is-active {
                color: var(--accent);
                background: var(--accent-subtle);
            }

            .body {
                flex: 1 1 auto;
                min-height: 0;
                width: 100%;
                box-sizing: border-box;
            }

            :host([mode='sidebar']) .body {
                display: flex;
                flex-direction: column;
                overflow: hidden;
            }

            :host([mode='sidebar']) .section {
                margin-bottom: 0;
            }

            :host([mode='sidebar']) .section-content {
                overflow-y: auto;
                overscroll-behavior: contain;
                -webkit-overflow-scrolling: touch;
                padding-bottom: var(--space-2);
            }

            :host([mode='page']) .body {
                overflow-y: auto;
                -webkit-overflow-scrolling: touch;
                padding: var(--space-2) var(--space-3) var(--space-6);
            }


            .section-subheader {
                padding: var(--space-3) var(--space-3) var(--space-1);
                color: var(--text-tertiary);
                font-size: var(--text-xs);
                font-weight: var(--font-semibold);
                text-transform: uppercase;
                letter-spacing: var(--tracking-wide);
            }

            .section-content {
                gap: var(--space-1);
            }
        `,
    ];
    private _channels: ControllerFor<'sync/channels'>;
    private _members: ResourceController;
    private _chatUi: ControllerFor<'sync/chat_ui'>;
    private _callUi: ControllerFor<'sync/call_ui'>;
    private _adhoc: OpController;
    private _callInvite: OpController;

    constructor() {
        super();
        this.mode = 'sidebar';
        this._channels = this.useResource('sync/channels', { autoload: true });
        this._members = this.useResource('sync/company_members', { autoload: true });
        this._chatUi = this.useSlice('sync/chat_ui');
        this._callUi = this.useSlice('sync/call_ui');
        this._adhoc = this.useOp('sync/channel_create_adhoc_call');
        this._callInvite = this.useOp('sync/calls_invite');
    }

    _searchQuery() {
        const slice = this._chatUi.value;
        if (!slice || typeof slice.sidebarSearchQuery !== 'string') return '';
        return slice.sidebarSearchQuery.trim().toLowerCase();
    }

    _searchScope() {
        const slice = this._chatUi.value;
        const s = slice && typeof slice.sidebarSearchScope === 'string' ? slice.sidebarSearchScope : 'all';
        if (s === 'groups' || s === 'direct') return s;
        return 'all';
    }

    _channelMatchesScope(channel: Record<string, unknown>, scope: string) {
        if (scope === 'all') return true;
        if (scope === 'groups') return channel.type !== 'direct';
        if (scope === 'direct') return channel.type === 'direct';
        return true;
    }

    _channelMatchesSearch(channel: Record<string, unknown>, search: string) {
        if (search === '') return true;
        if (channel.type === 'direct') {
            const peerName = isPlainRecord(channel.peer) && typeof channel.peer.display_name === 'string'
                ? channel.peer.display_name.toLowerCase()
                : '';
            return peerName.includes(search);
        }
        const title = typeof channel.name === 'string' ? channel.name.toLowerCase() : '';
        return title.includes(search);
    }

    _unifiedChats() {
        const search = this._searchQuery();
        const scope = this._searchScope();
        const filtered = this._channels.items.filter((c) => (
            this._channelMatchesSearch(c, search)
            && this._channelMatchesScope(c, scope)
        ));
        return filtered.slice().sort((a, b) => {
            const ta = typeof a.last_message_at === 'string' ? a.last_message_at : '';
            const tb = typeof b.last_message_at === 'string' ? b.last_message_at : '';
            if (ta === tb) return 0;
            return ta < tb ? 1 : -1;
        });
    }

    _membersWithoutDm() {
        if (this._searchScope() === 'groups') return [];
        const directs = this._channels.items.filter((c: Record<string, unknown>) => c.type === 'direct');
        const dmUserIds = new Set<string>();
        for (const dm of directs) {
            const peer = dm.peer;
            if (!isPlainRecord(peer)) continue;
            const userId = peer.user_id;
            if (typeof userId === 'string') dmUserIds.add(userId);
        }
        const search = this._searchQuery();
        let members = this._members.items.filter((m: Record<string, unknown>) => typeof m.user_id !== 'string' || !dmUserIds.has(m.user_id));
        if (search !== '') {
            members = members.filter((m: Record<string, unknown>) => resolveDisplayName(m).toLowerCase().includes(search));
        }
        return members;
    }

    _onOpenNamespaceSettings() {
        this.openModal('sync.namespace_settings', { name: DEFAULT_NAMESPACE });
    }

    _onCreateChannel() {
        this.openModal('sync.channel_create', { namespace: DEFAULT_NAMESPACE });
    }

    /**
     * Создание канала-встречи + invite + open overlay — единый путь и из сайдбара,
     * и из мобильной главной страницы. Логика идентична кнопке «Позвонить» в шапке.
     */
    async _startAdhocCallSession(channelId: string) {
        if (typeof channelId !== 'string' || channelId === '') return;
        await this._callInvite.run({ channel_id: channelId });
        const inv = this._callInvite.lastResult;
        if (!isPlainRecord(inv)) return;
        const callId = inv.call_id;
        if (typeof callId !== 'string') return;
        const invitedChannelId = inv.channel_id;
        const callType = inv.call_type;
        const roomName = inv.livekit_room_name;
        const livekitUrl = inv.livekit_url;
        const resolvedChannelId = typeof invitedChannelId === 'string' ? invitedChannelId : channelId;
        this._callUi.openOverlay({
            call_id: callId,
            channel_id: resolvedChannelId,
            call_type: typeof callType === 'string' ? callType : 'video',
            livekit_room_name: typeof roomName === 'string' ? roomName : null,
            livekit_url: typeof livekitUrl === 'string' ? livekitUrl : null,
        });
        this.openModal('sync.call_overlay', {
            callId,
            channelId: resolvedChannelId,
        });
    }

    async _onAdhocCall() {
        if (this._adhoc.busy || this._callInvite.busy) return;
        const now = new Date();
        const dateStr = now.toLocaleDateString();
        const timeStr = now.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
        const name = this.t('chat_view.adhoc_meet_channel_name', { date: dateStr, time: timeStr });
        const result = await this._adhoc.run({
            name,
            type: 'group',
            namespace: DEFAULT_NAMESPACE,
        });
        if (!isPlainRecord(result)) return;
        const channelId = result.channel_id;
        if (typeof channelId !== 'string') return;
        this.navigate('channel', { channelId });
        this.emit('adhoc-call-started', { channelId });
        await this._startAdhocCallSession(channelId);
    }

    _onSearchInput(e: CustomEvent<{ value: string }>) {
        this._chatUi.setSidebarSearch({ query: e.detail.value });
    }

    _onSearchScopeToggle(e: Event, kind: string) {
        e.stopPropagation();
        const cur = this._searchScope();
        if (kind === 'groups') {
            const next = cur === 'groups' ? 'all' : 'groups';
            this._chatUi.setSidebarSearchScope({ scope: next });
            return;
        }
        if (kind === 'direct') {
            const next = cur === 'direct' ? 'all' : 'direct';
            this._chatUi.setSidebarSearchScope({ scope: next });
        }
    }

    renderHeader() {
        const search = this._chatUi.value && typeof this._chatUi.value.sidebarSearchQuery === 'string'
            ? this._chatUi.value.sidebarSearchQuery
            : '';
        const scope = this._searchScope();
        const actions = html`
                    <button slot="actions" icon-only
                        type="button"
                        class="header-action-btn"
                        @click=${this._onOpenNamespaceSettings}
                        title=${this.t('sidebar.sync_defaults_tooltip')}
                        aria-label=${this.t('sidebar.sync_defaults_aria')}
                    >
                        <platform-icon name="settings" size="16"></platform-icon>
                    </button>
                    <button slot="actions" icon-only
                        type="button"
                        class="header-action-btn"
                        @click=${this._onAdhocCall}
                        ?disabled=${this._adhoc.busy || this._callInvite.busy}
                        title=${this.t('sidebar.create_sync_title')}
                        aria-label=${this.t('sidebar.namespace_meeting_btn')}
                    >
                        <platform-icon name="phone-plus" size="16"></platform-icon>
                    </button>
        `;
        return html`
            <div class="header">
                ${this.mode === 'page'
                    ? html`<page-header title=${this.t('channel_picker.title')}>${actions}</page-header>`
                    : html`<div class="header-actions">${actions}</div>`}
                <platform-modal-search-field
                    class="search-box" layout="fill"
                    .value=${search}
                    @change=${this._onSearchInput}
                    .placeholder=${this.t('sidebar.direct_search_placeholder')}
                    .accessibleName=${this.t('sidebar.direct_search_aria')}
                >
                    <div
                        slot="suffix"
                        class="search-scope"
                        role="group"
                        aria-label=${this.t('sidebar.search_scope_group_aria')}
                    >
                        <button
                            type="button"
                            class="search-scope-btn ${scope === 'groups' ? 'is-active' : ''}"
                            title=${this.t('sidebar.search_scope_groups_title')}
                            aria-label=${this.t('sidebar.search_scope_groups_title')}
                            aria-pressed=${scope === 'groups'}
                            @click=${(ev: Event) => this._onSearchScopeToggle(ev, 'groups')}
                        ><platform-icon name="users" size="12"></platform-icon></button>
                        <button
                            type="button"
                            class="search-scope-btn ${scope === 'direct' ? 'is-active' : ''}"
                            title=${this.t('sidebar.search_scope_direct_title')}
                            aria-label=${this.t('sidebar.search_scope_direct_title')}
                            aria-pressed=${scope === 'direct'}
                            @click=${(ev: Event) => this._onSearchScopeToggle(ev, 'direct')}
                        ><platform-icon name="user" size="12"></platform-icon></button>
                    </div>
                </platform-modal-search-field>
            </div>
        `;
    }

    renderChats() {
        const chats = this._unifiedChats();
        const members = this._membersWithoutDm();
        const empty = chats.length === 0 && members.length === 0;
        return html`
            <div class="body">
                <div class="section">
                    <div class="section-header">
                        <span class="section-title">${this.t('sidebar.section_chats')}</span>
                        <div class="section-actions">
                            <button
                                type="button"
                                class="section-action-btn"
                                @click=${this._onCreateChannel}
                                title=${this.t('sidebar.create_channel_title')}
                            >
                                <platform-icon name="plus" size="14"></platform-icon>
                            </button>
                        </div>
                    </div>
                    <div class="section-content">
                        ${chats.map((c) => html`<sync-channel-row .channel=${c}></sync-channel-row>`)}
                        ${members.length > 0 ? html`
                            <div class="section-subheader">${this.t('sidebar.subheader_start_dm')}</div>
                            ${members.map((m) => html`<sync-direct-member-row .member=${m}></sync-direct-member-row>`)}
                        ` : ''}
                        ${empty ? html`<platform-empty-state icon="chat" title=${this.t('sidebar.no_chats_yet')}></platform-empty-state>` : ''}
                    </div>
                </div>
            </div>
        `;
    }

    override render(): TemplateResult {
        return html`
            ${this.renderHeader()}
            ${this.renderChats()}
        `;
    }
}

customElements.define('sync-chat-list', SyncChatList);
