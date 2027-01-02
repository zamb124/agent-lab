/**
 * sync-chat-header — панель активного диалога с аватаром, присутствием и звонками.
 * На телефоне дополнительные действия доступны через меню.
 *
 * Источники: useResource('sync/channels'), useResource('sync/company_members'),
 *            select syncPresence (typing), syncCallUi.
 * Действия: openLinkedObject({ kind: 'user', id }), openModal('sync.channel_edit'),
 *           useOp('sync/calls_invite'), dispatch overlay_expanded.
 */

import { changeHighlight } from '@platform/lib/platform-element/change-highlight.js';
import { inlineIconAction } from '@platform/lib/styles/shared/button.styles.js';
import { changeStyles } from '@platform/lib/styles/shared/records.styles.js';
import { statusDot } from '@platform/lib/styles/shared/badge.styles.js';
import { regularIconAction, inlineActionRow } from '@platform/lib/styles/shared/button.styles.js';
import { priceActionStyles } from '@platform/lib/styles/shared/price-action.styles.js';
import '@platform/lib/components/platform-price-chip.js';
import { joinCall } from '../_helpers/call-actions.js';
import type { SyncPresenceSlice } from '../events/sync.types.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import type { OpController, ResourceController, ControllerFor } from '@platform/lib/base/use-resource.js';
import { menuItem, menuList } from '@platform/lib/styles/shared/action-menu.styles.js';
import { html, css, nothing } from 'lit';
import { buildScenarioDocumentationUrl, documentationService } from '@platform/lib/utils/documentation-url.js';
import { isStandaloneOrNativeAppShell } from '@platform/lib/utils/native-app-shell.js';
import { openPlatformLaraAssistant } from '@platform/lib/flow-ui/shell/preferences.js';
import type {CSSResultGroup, PropertyDeclarations, TemplateResult} from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import type { AuthUser } from '@platform/lib/events/reducers/auth.js';
import type { NetworkState } from '@platform/lib/events/reducers/network.js';
import type { ChannelRead } from '@platform/lib/events/wire/sync.gen.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-user-chip.js';
import '@platform/lib/components/platform-spinner.js';
import './sync-call-route.js';
import { chatAvatarStyles, chatPerson, chatSubtitle, renderChannelAvatar } from './_helpers/sync-chat-avatar.js';
import { buildChatSubtitle, supportCaption } from './_helpers/sync-channel-display.js';
import { UserAvatar } from '@platform/lib/components/user-avatar.js';
import { supportIdentity, resolveChannelTitle } from '../_helpers/sync-id-resolvers.js';
import { mobileStickyHeaderSyncChatHostStyles } from '@platform/lib/styles/shared/mobile-sticky-header.styles.js';

function isSyncPresenceSlice(value: unknown): value is SyncPresenceSlice {
    return isPlainRecord(value);
}

export class SyncChatHeader extends PlatformElement {
    static override properties: PropertyDeclarations = {
        channelId: { type: String },
        supportSource: { attribute: false },
        _menuOpen: { state: true },
        /** Узкий экран: в строке только звонок, остальные действия — под ⋯ */
        _headerMobile: { state: true },
    };
    declare channelId: string;
    declare supportSource?: string;
    private readonly locale = this.select(s => s.i18n.locale);
    declare _menuOpen: boolean;
    declare _headerMobile: boolean;

    static override styles: CSSResultGroup = [
        changeStyles,
        PlatformElement.styles,
        css`
        ${priceActionStyles}
        :host {
            display: flex;
            align-items: center;
            gap: var(--space-3);
            padding: var(--space-3) var(--island-page-inset);
            border-bottom: 1px solid var(--border-default);
            min-height: 72px;
            flex-shrink: 0;
            position: relative;
            z-index: 10;
        }
        :host([data-call-banner]) {
            background: var(--accent-gradient);
            color: var(--text-inverse);
        }
        ${chatAvatarStyles}
        .avatar {
            box-sizing: border-box;
            width: var(--regular-action-size);
            height: var(--regular-action-size);
            flex: none;
            align-items: center;
            justify-content: center;
        }
        .back-btn, .icon-btn { ${regularIconAction} }
        .back-btn {
            display: none;
            background: transparent;
            border: none;
            color: var(--text-primary);
            margin-left: calc(var(--space-2) * -1);
        }
        .back-btn:hover { background: var(--glass-tint-medium); }
        @media (max-width: 767px) {
            .back-btn { display: inline-flex; }
        }
        .text {
            container: identity / inline-size;
            display: flex;
            flex-direction: column;
            flex: 1;
            min-width: 0;
            gap: 2px;
        }
        .title-line { display: flex; align-items: center; gap: var(--space-1); min-width: 0; }
        .notification-state { display: inline-flex; flex: none; padding: var(--space-1); color: var(--text-secondary); }
        .restore-change { ${inlineIconAction} flex: none; color: var(--accent); }
        .title[data-remote-change] {
            width: fit-content;
            max-width: 100%;
            padding-inline: var(--space-2);
        }
        .title {
            font-weight: var(--font-semibold);
            font-size: var(--text-base);
            color: var(--text-primary);
            line-height: 1.2;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }
        .subtitle {
            font-size: var(--text-sm);
            color: var(--text-secondary);
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }
        .subtitle.online { color: var(--accent); font-weight: var(--font-medium); }
        .resume {
            padding: var(--space-1) 0;
            border: none;
            background: transparent;
            font: inherit;
            text-align: start;
            cursor: pointer;
            border-radius: var(--radius-sm);
        }
        .resume:focus-visible { outline: 2px solid var(--text-on-accent); outline-offset: 3px; }
        .resume .title, .resume .subtitle { color: var(--text-on-accent); }

        .actions {
            ${inlineActionRow}
            position: relative;
        }
        .icon-btn {
            background: var(--glass-tint-medium);
            border: none;
            color: var(--text-tertiary);
            transition: background var(--motion-duration-micro), color var(--motion-duration-micro);
        }
        .icon-btn:hover { background: var(--glass-tint-medium); color: var(--text-primary); }
        .icon-btn:focus-visible {
            outline: var(--focus-outline);
        }
        .price-action .accent {
            background: transparent;
            color: inherit;
        }
        .price-action .icon-btn:hover {
            background: var(--accent-subtle);
            color: var(--accent);
        }
        :host([data-call-banner]) .icon-btn {
            color: var(--text-inverse);
            background: color-mix(in srgb, var(--text-on-accent) 12%, transparent);
        }
        :host([data-call-banner]) .icon-btn:hover {
            background: color-mix(in srgb, var(--text-on-accent) 22%, transparent);
            color: var(--text-inverse);
        }
        .menu-flyout {
            position: absolute;
            right: 0;
            top: 100%;
            margin-top: 4px;
            min-width: min(220px, 90vw);
            max-height: 70dvh;
            overflow-y: auto;
            ${menuList}
            z-index: 30;
        }
        .menu-flyout :is(button, a) {
            ${menuItem}
            text-decoration: none;
        }
        .menu-flyout :is(button, a):hover { background: var(--glass-tint-medium); }
        .menu-flyout .ws-row {
            padding: var(--space-2) var(--space-3);
            color: var(--text-secondary);
            font-size: var(--text-xs);
            display: flex;
            align-items: center;
            gap: var(--space-1);
            border-top: 1px solid var(--glass-border-medium);
        }
        .ws-dot {
            ${statusDot}
            background: var(--text-tertiary);
        }
        .ws-dot.connected { background: var(--success); }
        .ws-dot.connecting { background: var(--warning); }
        .text .motion-skeleton { width: min(100%, 12rem); }
        .overflow-anchor {
            display: flex;
            position: relative;
            flex-shrink: 0;
        }
    `,
        mobileStickyHeaderSyncChatHostStyles,
    ];
    private _channels: ControllerFor<'sync/channels'>;
    private _members: ResourceController;
    private _authSel: SelectController<AuthUser | null>;
    private _presenceSel: SelectController<SyncPresenceSlice | undefined>;
    private _callUi: ControllerFor<'sync/call_ui'>;
    private _wsSel: SelectController<NetworkState>;
    private _rename?: OpController;
    private _callInvite: OpController;
    private _callAccept: OpController;
    private readonly avatar = new UserAvatar(this);
    private _headerMql: MediaQueryList | null;
    private _onDocClick: (e: Event) => void;
    private _onHeaderMqlChange: () => void;

    constructor() {
        super();
        this.channelId = '';
        this._menuOpen = false;
        this._headerMobile =
            typeof window !== 'undefined'
            && typeof window.matchMedia === 'function'
            && window.matchMedia('(max-width: 767px)').matches;
        this._channels = this.useResource('sync/channels');
        this._members = this.useResource('sync/company_members');
        this._authSel = this.select((s) => s.auth.user);
        this._presenceSel = this.select((s) => isSyncPresenceSlice(s.syncPresence) ? s.syncPresence : undefined);
        this._callUi = this.useSlice('sync/call_ui');
        this._wsSel = this.select((s) => s.network);
        this._callInvite = this.useOp('sync/calls_invite');
        this._callAccept = this.useOp('sync/calls_accept');
        this._onDocClick = (e: Event) => {
            if (!this._menuOpen) return;
            if (e.composedPath().some((n: EventTarget) => n === this)) return;
            this._menuOpen = false;
        };
        this._onHeaderMqlChange = () => {
            const next =
                typeof window !== 'undefined'
                && typeof window.matchMedia === 'function'
                && window.matchMedia('(max-width: 767px)').matches;
            if (next !== this._headerMobile) {
                this._headerMobile = next;
                if (!next) {
                    this._menuOpen = false;
                }
                this.requestUpdate();
            }
        };
        /** @type {MediaQueryList | null} */
        this._headerMql = null;
    }

    override connectedCallback(): void {
        super.connectedCallback();
        this.useDomEvent(document, 'pointerdown', this._onDocClick);
        if (typeof window !== 'undefined' && typeof window.matchMedia === 'function') {
            this._headerMql = window.matchMedia('(max-width: 767px)');
            this._headerMql.addEventListener('change', this._onHeaderMqlChange);
            const next = this._headerMql.matches;
            if (next !== this._headerMobile) {
                this._headerMobile = next;
            }
        }
    }

    override disconnectedCallback(): void {
        if (this._headerMql) {
            this._headerMql.removeEventListener('change', this._onHeaderMqlChange);
            this._headerMql = null;
        }
        super.disconnectedCallback();
    }

    _channel(): ChannelRead | undefined {
        return this._channels.items.find((c) => c.channel_id === this.channelId);
    }

    _onBackClick() {
        if (typeof history !== 'undefined' && history.length > 1) {
            history.back();
            return;
        }
        this.navigate('shell', {});
    }

    _onCall() {
        if (!this.channelId || this._callInvite.busy || this._callAccept.busy) return;
        const call = this._callUi.value.activeCallChannels[this.channelId];
        if (call) return joinCall(this._callUi, this._callAccept, call.call_id);
        return this._callInvite.run({channel_id: this.channelId});
    }

    _onSettings() {
        if (!this.channelId) return;
        this.openModal('sync.channel_edit', { channelId: this.channelId });
    }

    private _renderGuide() {
        const service = this.supportSource ? documentationService(this.supportSource) : undefined;
        const url = buildScenarioDocumentationUrl({
            service: service ?? 'sync',
            slug: service ? null : 'support-channel-platform-team-reply',
            locale: this.locale.value,
        });
        const icon = html`<platform-icon name="book-open" size="16"></platform-icon>`;
        if (isStandaloneOrNativeAppShell()) {
            return html`<button type="button" data-action="guide" @click=${() => {
                this._menuOpen = false;
                this.copyToClipboard(url, {
                    success_i18n_key: 'sync:context_menu.toast_copied',
                    error_i18n_key: 'sync:context_menu.toast_copy_failed',
                });
            }}>${icon}${this.t('support.copy_guide')}</button>`;
        }
        return html`<a data-action="guide" href=${url} target="_blank" rel="noopener noreferrer"
            @click=${() => { this._menuOpen = false; }}>${icon}${this.t('menu.documentation', null, 'platform')}</a>`;
    }

    _onMembers() {
        if (!this.channelId || this._channel()?.type === 'support') return;
        this.openModal('sync.channel_members_add', { channelId: this.channelId });
    }

    _onMoreToggle() {
        this._menuOpen = !this._menuOpen;
    }

    _onExpandCall() {
        this._callUi.expandOverlay(null);
    }

    _onHangupCall(e: Event) {
        e.stopPropagation();
        const callUi = this._callUi.value;
        if (!callUi || !callUi.activeCall || typeof callUi.activeCall.call_id !== 'string') return;
        this._callUi.requestHangup({ call_id: callUi.activeCall.call_id });
    }

    _onPeerClick(channel: ChannelRead | null) {
        if (channel === null || !channel.peer) return;
        const userId = channel.peer.user_id;
        if (typeof userId !== 'string') return;
        this.openLinkedObject({ kind: 'user', id: userId });
    }

    override render(): TemplateResult {
        const channel = this._channel();
        const back = html`
            <button type="button" class="back-btn" @click=${this._onBackClick} aria-label=${this.t('chat_header.back')}>
                <platform-icon name="arrow-left" size="20"></platform-icon>
            </button>
        `;
        if (!channel) {
            this.removeAttribute('data-call-banner');
            return html`
                ${back}
                <span class="avatar channel-placeholder" aria-hidden="true">
                    <platform-icon name="chat" size="22"></platform-icon>
                </span>
                <div class="text">
                    ${this._channels.loading
                        ? html`<span class="motion-skeleton" data-shape="line" aria-hidden="true"></span>`
                        : html`<span class="title">${this.t('chat_header.channel_fallback')}</span>`}
                </div>
            `;
        }
        const presence = this._presenceSel.value;
        const typingByChannel = presence && presence.typingByChannel ? presence.typingByChannel : null;
        const me = this._authSel.value;
        const myUserId = me && typeof me.user_id === 'string' ? me.user_id : '';
        const callUi = this._callUi.value;
        const support = supportIdentity(channel);
        const managed = channel.type === 'support';
        const caption = support && supportCaption(support, myUserId, key => this.t(key));
        const title = managed ? caption?.title ?? this.t('support.unavailable') : resolveChannelTitle(channel);
        const peer = channel.type === 'direct' ? chatPerson(channel.peer, this._members.items) : null;
        const subtitle = managed ? caption?.detail : buildChatSubtitle({
            channel,
            peer,
            typingByChannel,
            t: (k, vars) => this.t(k, vars),
            myUserId,
            members: this._members.items,
        });
        const active = callUi.activeCall;
        const current = callUi.activeCallChannels[this.channelId];
        const minimized = callUi.overlayMinimized && !!active
            && (active.channel_id === this.channelId || current?.call_id === active.call_id);
        this.toggleAttribute('data-call-banner', minimized);
        const action = current ? this.t('bubble.call_boundary_join_title') : this.t('chat_header.action_call');
        const network = this._wsSel.value;
        const wsConnected = network.ws.status === 'open';
        const wsConnecting = network.ws.status === 'connecting';
        return html`
            ${back}
            ${minimized ? html`
                <sync-call-route compact .route=${callUi.mediaRoute}></sync-call-route>
                <button type="button" class="text resume" @click=${this._onExpandCall}>
                    <span class="title">${this.t('chat_view.call_banner_title')}</span>
                    <span class="subtitle">${this.t('chat_view.call_banner_subtitle')}</span>
                </button>
            ` : html`
                ${renderChannelAvatar(this.avatar, channel, peer, false, {
                    label: this.t('chat_view.peer_profile_aria'), open: () => this._onPeerClick(channel),
                })}
                <div class="text">
                    <div class="title-line">${changeHighlight(channel.channel_id, title,
                        (changed, undo) => html`<div class="title" ?data-remote-change=${changed}>${title}</div>${undo}`,
                        channel.created_by_user_id === myUserId && channel.name === title &&
                            (channel.type === 'group' || channel.type === 'topic') ? {
                                label: this.t('chat_header.restore_title'),
                                version: title,
                                restore: async expected => {
                                    this._rename ??= this.useOp('sync/channel_update');
                                    return await this._rename.run({
                                        channel_id: channel.channel_id, body: {name: title, expected_name: expected},
                                    }) !== null;
                                },
                            } : undefined,
                    )}${changeHighlight(channel.channel_id, String(!!channel.notifications_muted), changed => {
                        if (!changed && !channel.notifications_muted) return html``;
                        const label = this.t(channel.notifications_muted ? 'channel_notifications.muted' : 'channel_notifications.enabled');
                        return html`<span class="notification-state" role="img" ?data-remote-change=${changed}
                            aria-label=${label} title=${label}>
                            <platform-icon name=${channel.notifications_muted ? 'volume-off' : 'volume-up'} size="16"></platform-icon>
                        </span>`;
                    })}</div>
                    ${chatSubtitle(subtitle, peer, key => this.t(key))}
                </div>
            `}
            <div class="actions">
                ${minimized ? html`
                    <button class="icon-btn" @click=${this._onHangupCall} title=${this.t('chat_view.call_banner_hangup_aria')} aria-label=${this.t('chat_view.call_banner_hangup_aria')}>
                        <platform-icon name="phone-off" size="18"></platform-icon>
                    </button>
                ` : html`
                    ${managed ? nothing : html`
                        <div class="price-action">
                            <button type="button" class="icon-btn accent" @click=${this._onCall}
                                ?disabled=${this._callInvite.busy || this._callAccept.busy} title=${action} aria-label=${action}>
                                <platform-icon name=${current ? 'videocam' : 'phone'} size="20"></platform-icon>
                            </button>
                            <platform-price-chip action="room" compact></platform-price-chip>
                        </div>`}
                    ${this._headerMobile ? nothing : html`
                        <button class="icon-btn" @click=${this._onSettings} title=${this.t('chat_header.action_settings')} aria-label=${this.t('chat_header.action_settings')}>
                            <platform-icon name="settings" size="20"></platform-icon>
                        </button>
                    `}
                    <div class="overflow-anchor">
                        <button
                            type="button"
                            class="icon-btn"
                            aria-expanded=${String(this._menuOpen)}
                            aria-haspopup="true"
                            @click=${this._onMoreToggle}
                            title=${this.t('chat_view.more_title')}
                            aria-label=${this.t('chat_view.more_title')}
                        >
                            <platform-icon name="more-vertical" size="20"></platform-icon>
                        </button>
                        ${this._menuOpen ? html`
                            <div class="menu-flyout" @click=${(e: Event) => e.stopPropagation()}>
                                <button type="button" data-action="assistant" @click=${() => {
                                    this._menuOpen = false;
                                    openPlatformLaraAssistant();
                                }}>
                                    <platform-icon name="sparkle" size="16"></platform-icon>
                                    ${this.t('chat_header.action_assistant')}
                                </button>
                                ${managed ? html`
                                    ${this._renderGuide()}
                                    <button type="button" data-action="meeting" @click=${() => {
                                        this._menuOpen = false;
                                        this.openModal('platform.calendar', {composeMeeting: true});
                                    }}>
                                        <platform-icon name="calendar" size="16"></platform-icon>
                                        ${this.t('support.schedule')}
                                    </button>
                                ` : html`
                                    <button type="button" data-action="members" @click=${() => { this._menuOpen = false; this._onMembers(); }}>
                                        <platform-icon name="users" size="14"></platform-icon>
                                        ${this.t('chat_header.action_members')}
                                    </button>
                                `}
                                ${this._headerMobile ? html`
                                    <button type="button" @click=${() => { this._menuOpen = false; this._onSettings(); }}>
                                        <platform-icon name="settings" size="14"></platform-icon>
                                        ${this.t('chat_header.action_settings')}
                                    </button>
                                ` : nothing}
                                <div class="ws-row">
                                    <span class=${wsConnected ? 'ws-dot connected' : (wsConnecting ? 'ws-dot connecting' : 'ws-dot')}></span>
                                    ${wsConnected
                                        ? this.t('chat_header.ws_status_connected')
                                        : (wsConnecting ? this.t('chat_header.ws_status_connecting') : this.t('chat_header.ws_status_disconnected'))}
                                </div>
                            </div>
                        ` : ''}
                    </div>
                `}
            </div>
        `;
    }
}

customElements.define('sync-chat-header', SyncChatHeader);
