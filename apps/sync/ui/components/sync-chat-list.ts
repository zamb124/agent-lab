import { actionRow } from '@platform/lib/styles/shared/button.styles.js';
import { formatPlatformDate, formatPlatformTime } from '@platform/lib/utils/format-platform-date.js';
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
import { repeat } from 'lit/directives/repeat.js';
import type {CSSResultGroup, PropertyDeclarations, TemplateResult} from 'lit';
import { ChangedEntries } from '@platform/lib/platform-element/change-highlight.js';
import { changeStyles } from '@platform/lib/styles/shared/records.styles.js';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import {
    sidebarNavItemStyles,
    sidebarSectionStyles,
} from '@platform/lib/styles/shared/sidebar.styles.js';
import { resolveDisplayName, channelMatchesSearch } from '../_helpers/sync-id-resolvers.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-button.js';
import './sync-channel-row.js';
import './sync-direct-member-row.js';
import { chatBadges, chatBadgeStyles } from './sync-chat-shortcut.js';
import { renderChannelListState } from './_helpers/sync-channel-display.js';

const DEFAULT_NAMESPACE = 'default';

export class SyncChatList extends PlatformElement {
    static i18nNamespace = 'sync';

    static override properties: PropertyDeclarations = {
        compact: { type: Boolean, reflect: true },
        mode: { type: String, reflect: true },
    };
    declare compact: boolean;
    declare mode: string;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        changeStyles,
        sidebarNavItemStyles,
        sidebarSectionStyles,
        chatBadgeStyles,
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
                margin-bottom: 0;
                border-bottom: 1px solid var(--border-subtle);
            }

            .header-actions {
                ${actionRow}
                justify-content: flex-end;
                padding: 0 var(--space-1);
            }

            .search-scope {
                display: inline-flex;
                flex-shrink: 0;
                align-items: center;
                gap: var(--toolbar-action-gap);
                padding: 2px;
                margin-left: var(--toolbar-action-gap);
                border-radius: var(--radius-full);
                background: color-mix(in srgb, var(--glass-tint-medium) 65%, transparent);
            }
            .search-scope-btn {
                display: inline-flex;
                align-items: center;
                justify-content: center;
                width: var(--control-height-micro);
                height: var(--control-height-micro);
                padding: 0;
                border: none;
                border-radius: var(--radius-full);
                background: transparent;
                color: var(--text-tertiary);
                cursor: pointer;
                transition: color var(--motion-duration-micro);
            }
            :host([mode='page']) .search-scope-btn {
                width: var(--control-height-compact);
                height: var(--control-height-compact);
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
                padding: 0 var(--island-page-inset) var(--space-6);
            }


            :host([compact]) .section-header,
            :host([compact]) .section-subheader,
            :host([compact]) platform-empty-state { display: none; }

            .section-subheader {
                padding: var(--space-3) var(--space-3) var(--space-1);
                color: var(--text-tertiary);
                font-size: var(--text-xs);
                font-weight: var(--font-semibold);
                text-transform: uppercase;
                letter-spacing: var(--tracking-wide);
            }

            .support-toggle {
                position: relative;
                display: flex;
                flex: none;
                align-items: center;
                gap: var(--space-1);
                min-height: 44px;
                padding: var(--space-2) var(--space-3);
                margin-top: var(--space-1);
                background: transparent;
                border: 0;
                border-radius: var(--radius-full);
                color: var(--text-secondary);
                font: inherit;
                text-align: start;
                cursor: pointer;
                transition: var(--motion-transition-interactive);
            }
            .support-label {
                flex: 1;
                min-width: 0;
                margin-inline-start: var(--space-1);
                font-size: var(--text-sm);
                font-weight: var(--font-medium);
                overflow-wrap: anywhere;
            }
            .support-count {
                color: var(--text-tertiary);
                font-size: var(--text-xs);
                font-variant-numeric: tabular-nums;
            }
            .support-toggle:hover { background: var(--glass-tint-medium); color: var(--text-primary); }
            .support-toggle:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; }
            .support-toggle[aria-expanded='true'],
            .support-toggle[data-selected] {
                background: var(--accent-subtle);
                color: var(--accent);
            }
            :host([compact]) .support-toggle {
                min-height: 48px;
                padding: var(--space-1);
                justify-content: center;
            }

            .section-content,
            #support-chats:not([hidden]) {
                gap: var(--space-1);
            }
            .section-content { container: chat-list / inline-size; }
            @container chat-list (max-width: 16.25rem) {
                .support-toggle:has(.badge) { padding-inline: 0; }
                .support-toggle:has(.badge) .support-label { margin-inline-start: 0; }
                :host(:not([compact])) .support-toggle:has(.badge) platform-icon[name="folder"] { display: none; }
            }
            #support-chats:not([hidden]) {
                display: flex;
                flex-direction: column;
                flex: none;
            }
        `,
    ];
    private readonly activeCompany = this.select(s => s.auth.activeCompanyId);
    private readonly viewer = this.select(s => s.auth.user?.user_id);
    private readonly current = this.select(s => s.router.routeKey === 'channel' ? s.router.params.channelId : undefined);
    private readonly inboxOpen = this.select(s => s.router.routeKey === 'support_inbox');
    private _channels: ControllerFor<'sync/channels'>;
    private _members: ResourceController;
    private _chatUi: ControllerFor<'sync/chat_ui'>;
    private _adhoc: OpController;
    private _callInvite: OpController;

    private readonly changes = new ChangedEntries(this);

    constructor() {
        super();
        this.compact = false;
        this.mode = 'sidebar';
        this._channels = this.useResource('sync/channels', { autoload: true });
        this._members = this.useResource('sync/company_members', { autoload: true });
        this._chatUi = this.useSlice('sync/chat_ui');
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

    _unifiedChats() {
        const search = this._searchQuery();
        const scope = this._searchScope();
        const filtered = this._channels.items.filter((c) => (
            channelMatchesSearch(c, search, this.t('support.title'))
            && this._channelMatchesScope(c, scope)
        ));
        return filtered.sort((a, b) => {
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

    async _onAdhocCall() {
        if (this._adhoc.busy || this._callInvite.busy) return;
        const now = new Date();
        const dateStr = formatPlatformDate(now, this.platformLocale);
        const timeStr = formatPlatformTime(now, this.platformLocale);
        const name = this.t('chat_view.adhoc_meet_channel_name', { date: dateStr, time: timeStr });
        const result = await this._adhoc.run({
            name,
            type: 'group',
            namespace: DEFAULT_NAMESPACE,
        });
        if (!isPlainRecord(result)) return;
        const channelId = result.channel_id;
        if (typeof channelId !== 'string' || !channelId) return;
        this.navigate('channel', { channelId });
        await this._callInvite.run({ channel_id: channelId });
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
            <platform-button slot="actions" icon-only icon="settings" variant="ghost"
                class="header-action-btn" @click=${this._onOpenNamespaceSettings}
                title=${this.t('sidebar.sync_defaults_tooltip')}
                aria-label=${this.t('sidebar.sync_defaults_aria')}></platform-button>
            <platform-button slot="actions" icon-only icon="phone-plus" variant="ghost"
                class="header-action-btn" @click=${this._onAdhocCall}
                ?disabled=${this._adhoc.busy || this._callInvite.busy}
                title=${this.t('sidebar.create_sync_title')}
                aria-label=${this.t('sidebar.namespace_meeting_btn')}></platform-button>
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
                        ><platform-icon name="users" size="16"></platform-icon></button>
                        <button
                            type="button"
                            class="search-scope-btn ${scope === 'direct' ? 'is-active' : ''}"
                            title=${this.t('sidebar.search_scope_direct_title')}
                            aria-label=${this.t('sidebar.search_scope_direct_title')}
                            aria-pressed=${scope === 'direct'}
                            @click=${(ev: Event) => this._onSearchScopeToggle(ev, 'direct')}
                        ><platform-icon name="user" size="16"></platform-icon></button>
                    </div>
                </platform-modal-search-field>
            </div>
        `;
    }

    private async toggleSupport() {
        this._chatUi.toggleSupportChats(null);
        await this.updateComplete;
        if (!this._chatUi.value.supportChatsOpen) return;
        // Если папка у нижней границы, показываем содержимое, сохраняя кнопку в поле зрения.
        const viewport = this.renderRoot.querySelector<HTMLElement>(this.mode === 'page' ? '.body' : '.section-content');
        const toggle = this.renderRoot.querySelector('.support-toggle');
        const panel = this.renderRoot.querySelector('#support-chats');
        if (!viewport || !toggle || !panel) return;
        const bounds = viewport.getBoundingClientRect();
        const overflow = panel.getBoundingClientRect().bottom - bounds.bottom;
        const room = toggle.getBoundingClientRect().top - bounds.top;
        if (overflow > 0 && room > 0) viewport.scrollTop += Math.min(overflow, room);
    }

    private renderSupportToggle(open: boolean, selected: boolean, total: number, unread: number, mentions: number) {
        const label = this.t('support.chats');
        const description = [
            label,
            total > 0 ? total : '',
            unread > 0 ? this.t('support.chats_unread', { count: unread }) : '',
            mentions > 0 ? this.t('support.chats_mentions', { count: mentions }) : '',
        ].filter(Boolean).join(' · ');
        return html`
            <button type="button" class="support-toggle"
                aria-controls="support-chats" aria-expanded=${open ? 'true' : 'false'}
                aria-label=${description} title=${description}
                ?data-selected=${selected && !open}
                @click=${this.toggleSupport}>
                <platform-icon name="folder" size="18"></platform-icon>
                ${this.compact ? null : html`<span class="support-label">${label}</span>`}
                ${!open && (unread || mentions)
                    ? chatBadges({ unread_count: unread, mention_unread_count: mentions }, this.compact)
                    : !this.compact && total ? html`<span class="support-count">${total}</span>` : null}
                ${this.compact ? null : html`<platform-icon name=${open ? 'chevron-down' : 'chevron-right'} size="14"></platform-icon>`}
            </button>
        `;
    }

    private renderChannelGroups(chats: ReturnType<SyncChatList['_unifiedChats']>) {
        const ordinary: typeof chats = [];
        const own: typeof chats = [];
        const incoming: typeof chats = [];
        const search = this._searchQuery() !== '';
        const queue = this.activeCompany.value === 'system' && !search && this._searchScope() !== 'direct';
        const open = this._chatUi.value.supportChatsOpen;
        let selected = queue && this.inboxOpen.value;
        let unread = 0;
        let mentions = 0;
        for (const chat of chats) {
            if (chat.type !== 'support') {
                ordinary.push(chat);
                continue;
            }
            unread += chat.unread_count ?? 0;
            mentions += chat.mention_unread_count ?? 0;
            selected ||= chat.channel_id === this.current.value;
            const mine = chat.company_id === this.activeCompany.value
                && (!chat.support_requester_id || chat.support_requester_id === this.viewer.value);
            (mine ? own : incoming).push(chat);
        }
        const total = own.length + incoming.length;
        const rows = (items: typeof chats) => repeat(items, c => c.channel_id, c => html`
            <sync-channel-row ?data-remote-change=${this.changes.has(c.channel_id)} ?compact=${this.compact} .channel=${c}></sync-channel-row>
        `);
        const visible = open || search;
        const folder = total || queue ? html`
            ${search ? null : this.renderSupportToggle(open, selected, total, unread, mentions)}
            <div id="support-chats" ?hidden=${!visible}>
                ${visible && queue ? html`
                    <platform-button class="support-inbox" variant="ghost" icon="message-square"
                        ?icon-only=${this.compact} title=${this.t('support.queue')}
                        aria-label=${this.t('support.queue')}
                        @click=${() => this.navigate('support_inbox')}></platform-button>
                ` : null}
                ${visible && own.length ? html`
                    <div class="section-subheader">${this.t('support.own')}</div>
                    ${rows(own)}
                ` : null}
                ${visible && incoming.length ? html`
                    <div class="section-subheader">${this.t('support.incoming')} · ${incoming.length}</div>
                    ${rows(incoming)}
                ` : null}
            </div>
        ` : null;
        return html`${rows(ordinary)}${folder}`;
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
                        ${this.renderChannelGroups(chats)}
                        ${members.length > 0 ? html`
                            <div class="section-subheader">${this.t('sidebar.subheader_start_dm')}</div>
                            ${members.map((m) => html`<sync-direct-member-row ?compact=${this.compact} .member=${m}></sync-direct-member-row>`)}
                        ` : ''}
                        ${empty && !this.compact ? renderChannelListState(
                            this._channels, this._searchScope() === 'groups' ? null : this._members,
                            this.t(this._searchQuery() || this._searchScope() !== 'all' ? 'sidebar.no_matches' : 'sidebar.no_chats_yet'),
                            key => this.t(key),
                        ) : null}
                    </div>
                </div>
            </div>
        `;
    }

    override render(): TemplateResult {
        const channels = this._channels;
        if (channels.state.lastListQuery && !channels.loading && !channels.refreshing && !channels.error) {
            this.changes.observe(JSON.stringify([this.activeCompany.value, this.viewer.value]), channels.items,
                row => row.channel_id, row => JSON.stringify([row.name, row.unread_count, row.mention_unread_count]));
        }
        return html`
            ${this.compact ? null : this.renderHeader()}
            ${this.renderChats()}
        `;
    }
}

customElements.define('sync-chat-list', SyncChatList);
