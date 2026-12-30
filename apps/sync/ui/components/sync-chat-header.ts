/**
 * sync-chat-header — панель активного диалога с аватаром, присутствием и звонками.
 * На телефоне дополнительные действия доступны через меню.
 *
 * Источники: useResource('sync/channels'), useResource('sync/company_members'),
 *            select syncPresence (typing), syncCallUi.
 * Действия: openLinkedObject({ kind: 'user', id }), openModal('sync.channel_edit'),
 *           useOp('sync/calls_invite'), dispatch overlay_expanded.
 */

import '@platform/lib/components/platform-price-chip.js';
import { joinCall } from '../_helpers/call-actions.js';
import type { SyncPresenceSlice } from '../events/sync.types.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import type { OpController, ResourceController, ControllerFor } from '@platform/lib/base/use-resource.js';
import { html, css, nothing } from 'lit';
import { buildScenarioDocumentationUrl, documentationService } from '@platform/lib/utils/documentation-url.js';
import { isStandaloneOrNativeAppShell } from '@platform/lib/utils/native-app-shell.js';
import { openPlatformLaraAssistant } from '@platform/lib/flow-ui/shell/preferences.js';
import type {CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult} from 'lit';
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
import { buildChatSubtitle, supportAvatar } from './_helpers/sync-channel-display.js';
import { isOnline, findCompanyMember } from '../_helpers/sync-presence.js';
import { resolveAvatarImageSrc } from '@platform/lib/utils/placeholder-avatar.js';
import { initialsFromName, syncAvatarHueVar } from '../_helpers/sync-hue.js';
import { supportIdentity, resolveChannelTitle, resolveDisplayName } from '../_helpers/sync-id-resolvers.js';
import { syncChannelPlaceholderCollection } from '../_helpers/sync-channel-placeholder-collection.js';
import { mobileStickyHeaderSyncChatHostStyles } from '@platform/lib/styles/shared/mobile-sticky-header.styles.js';

function isSyncPresenceSlice(value: unknown): value is SyncPresenceSlice {
    return isPlainRecord(value);
}

export class SyncChatHeader extends PlatformElement {
    static override properties: PropertyDeclarations = {
        channelId: { type: String },
        supportSource: { attribute: false },
        _menuOpen: { state: true },
        _headerAvatarFailed: { state: true },
        /** Узкий экран: в строке только звонок, остальные действия — под ⋯ */
        _headerMobile: { state: true },
    };
    declare channelId: string;
    declare supportSource?: string;
    private readonly locale = this.select(s => s.i18n.locale);
    declare _menuOpen: boolean;
    declare _headerAvatarFailed: boolean;
    declare _headerMobile: boolean;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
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
        /* Mobile shell 2026: гамбургер удалён, back-кнопка только на мобиле для channel-маршрута */
        .back-btn {
            display: none;
            background: transparent;
            border: none;
            color: var(--text-primary);
            padding: var(--space-2);
            margin-left: calc(var(--space-2) * -1);
            border-radius: var(--radius-full);
            cursor: pointer;
        }
        .back-btn:hover { background: var(--glass-tint-medium); }
        @media (max-width: 767px) {
            .back-btn, .icon-btn {
                display: inline-flex;
                align-items: center;
                justify-content: center;
                flex: none;
                width: var(--control-height);
                height: var(--control-height);
            }
        }
        .avatar {
            width: 44px;
            height: 44px;
            border-radius: 50%;
            display: inline-flex;
            align-items: center;
            justify-content: center;
            color: var(--text-inverse);
            font-weight: var(--font-semibold);
            font-size: var(--text-sm);
            flex-shrink: 0;
            position: relative;
            overflow: hidden;
            background: var(--accent-subtle);
            box-shadow: var(--glass-shadow-subtle), inset 0 0 0 1px color-mix(in srgb, var(--text-primary) 8%, transparent);
            cursor: pointer;
            transition: transform var(--motion-duration-micro);
        }
        .avatar.pastel-initials {
            --sync-avatar-h: 0;
            background: hsl(var(--sync-avatar-h), var(--sync-pastel-avatar-s-bg), var(--sync-pastel-avatar-l-bg));
            color: hsl(var(--sync-avatar-h), var(--sync-pastel-avatar-s-fg), var(--sync-pastel-avatar-l-fg));
        }
        .avatar:hover { transform: scale(1.05); }
        .avatar img {
            width: 100%;
            height: 100%;
            object-fit: cover;
            border-radius: 50%;
        }
        .presence-dot {
            position: absolute;
            right: 0;
            bottom: 0;
            width: 12px;
            height: 12px;
            border-radius: 50%;
            background: var(--success);
            border: 2px solid var(--bg-elevated);
        }
        .text {
            display: flex;
            flex-direction: column;
            flex: 1;
            min-width: 0;
            gap: 2px;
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
            display: inline-flex;
            align-items: center;
            gap: var(--space-1);
            position: relative;
        }
        .actions-divider {
            width: 1px;
            height: 24px;
            background: var(--glass-border-medium);
            margin: 0 var(--space-1);
        }
        .icon-btn {
            background: var(--glass-tint-medium);
            border: none;
            color: var(--text-tertiary);
            padding: 10px;
            cursor: pointer;
            border-radius: var(--radius-full);
            display: inline-flex;
            align-items: center;
            justify-content: center;
            transition: background var(--motion-duration-micro), color var(--motion-duration-micro);
        }
        .icon-btn:hover { background: var(--glass-tint-medium); color: var(--text-primary); }
        .icon-btn:focus-visible {
            outline: var(--focus-outline);
        }
        .icon-btn.accent:hover {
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
            background: var(--glass-solid-medium);
            border: 1px solid var(--glass-border-medium);
            border-radius: var(--radius-md);
            box-shadow: var(--glass-shadow-medium);
            padding: var(--space-1) 0;
            z-index: 30;
        }
        .menu-flyout :is(button, a) {
            box-sizing: border-box;
            text-decoration: none;
            display: flex;
            align-items: center;
            gap: var(--space-2);
            width: 100%;
            background: transparent;
            border: none;
            text-align: left;
            padding: var(--space-2) var(--space-3);
            color: var(--text-primary);
            cursor: pointer;
            font-size: var(--text-sm);
        }
        @media (max-width: 767px) {
            .menu-flyout :is(button, a) { min-height: var(--platform-bottom-nav-tap-target); }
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
            width: 8px;
            height: 8px;
            border-radius: 50%;
            background: var(--text-tertiary);
        }
        .ws-dot.connected { background: var(--success); }
        .ws-dot.connecting { background: var(--warning); }
        .avatar.channel-placeholder { color: var(--accent); }
        .text .motion-skeleton { width: min(100%, 12rem); height: 1em; }
        .overflow-anchor {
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
    private _callInvite: OpController;
    private _callAccept: OpController;
    private _headerAvatarSig: string;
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
        this._headerAvatarFailed = false;
        this._headerAvatarSig = '';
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

    override updated(changed: PropertyValues<this>): void {
        super.updated?.(changed);
        const channel = this._channel();
        if (channel) {
            const peer = channel.peer;
            let sig;
            if (channel.type === 'direct' && peer) {
                const au = typeof peer.avatar_url === 'string' ? peer.avatar_url : '';
                sig = `dm:${peer.user_id}|${au}`;
            } else {
                const id = typeof channel.channel_id === 'string' ? channel.channel_id : '';
                const au = typeof channel.avatar_url === 'string' ? channel.avatar_url : '';
                const coll = syncChannelPlaceholderCollection(channel);
                sig = `ch:${id}|${au}|${coll}`;
            }
            if (this._headerAvatarSig !== sig) {
                this._headerAvatarSig = sig;
                this._headerAvatarFailed = false;
            }
        }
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

    _onHeaderAvatarError() {
        this._headerAvatarFailed = true;
    }

    _renderAvatar(channel: ChannelRead) {
        const support = supportIdentity(channel);
        if (support) return supportAvatar(support);
        const peer = channel.peer;
        if (channel.type === 'direct' && peer) {
            const member = findCompanyMember(this._members.items, peer.user_id);
            const online = isOnline(member);
            const name = resolveDisplayName(peer);
            const hueVar = syncAvatarHueVar(peer.user_id);
            if (this._headerAvatarFailed) {
                return html`
                    <span class="avatar pastel-initials" style=${hueVar} @click=${() => this._onPeerClick(channel)}>
                        ${initialsFromName(name)}
                        ${online ? html`<span class="presence-dot"></span>` : ''}
                    </span>
                `;
            }
            const peerUrl = typeof peer.avatar_url === 'string' && peer.avatar_url !== ''
                ? peer.avatar_url
                : null;
            const resolved = resolveAvatarImageSrc({ avatarUrl: peerUrl, seed: peer.user_id });
            return html`
                <span class="avatar" @click=${() => this._onPeerClick(channel)}>
                    <img src=${resolved.src} alt="" @error=${this._onHeaderAvatarError} />
                    ${online ? html`<span class="presence-dot"></span>` : ''}
                </span>
            `;
        }
        const seed = typeof channel.channel_id === 'string' ? channel.channel_id : 'sync';
        const hueVar = syncAvatarHueVar(seed);
        const name = typeof channel.name === 'string' && channel.name !== '' ? channel.name : '#';
        if (this._headerAvatarFailed) {
            return html`
                <span class="avatar pastel-initials" style=${hueVar}>
                    ${initialsFromName(name)}
                </span>
            `;
        }
        const chUrl = typeof channel.avatar_url === 'string' && channel.avatar_url !== ''
            ? channel.avatar_url
            : null;
        const resolved = resolveAvatarImageSrc({
            avatarUrl: chUrl,
            seed,
            collection: syncChannelPlaceholderCollection(channel),
        });
        return html`
            <span class="avatar">
                <img src=${resolved.src} alt="" @error=${this._onHeaderAvatarError} />
            </span>
        `;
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
                        ? html`<span class="motion-skeleton" aria-hidden="true"></span>`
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
        const title = managed ? support?.name ?? this.t('support.unavailable') : resolveChannelTitle(channel);
        const subtitle = managed ? [this.t(support?.requester ? 'support.private' : 'support.title'), support?.address, support?.requesterName].filter(Boolean).join(' · ') : buildChatSubtitle({
            channel,
            typingByChannel,
            t: (k, vars) => this.t(k, vars),
            myUserId,
            members: this._members.items,
        });
        const peerUserId = channel.peer?.user_id;
        const isPeerOnline = channel.type === 'direct'
            && peerUserId !== undefined
            && isOnline(findCompanyMember(this._members.items, peerUserId));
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
                ${this._renderAvatar(channel)}
                <div class="text">
                    <div class="title">${title}</div>
                    ${subtitle ? html`<div class="subtitle ${isPeerOnline ? 'online' : ''}">${subtitle}</div>` : ''}
                </div>
            `}
            <div class="actions">
                ${minimized ? html`
                    <button class="icon-btn" @click=${this._onHangupCall} title=${this.t('chat_view.call_banner_hangup_aria')} aria-label=${this.t('chat_view.call_banner_hangup_aria')}>
                        <platform-icon name="phone-off" size="18"></platform-icon>
                    </button>
                ` : html`
                    ${managed ? nothing : html`<platform-price-chip action="room" compact></platform-price-chip>
                    <button type="button" class="icon-btn accent" @click=${this._onCall}
                        ?disabled=${this._callInvite.busy || this._callAccept.busy} title=${action} aria-label=${action}>
                        <platform-icon name=${current ? 'videocam' : 'phone'} size="20"></platform-icon>
                    </button>`}
                    ${this._headerMobile ? nothing : html`
                        <span class="actions-divider"></span>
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
