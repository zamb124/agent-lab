/**
 * sync-channel-row — строка канала / DM в sidebar.
 *
 * Источники:
 *   select router — открытый канал, для подсветки.
 *   select syncPresence                — typing preview.
 *   useResource('sync/company_members') — online-dot DM.
 *   select syncCallUi.activeCallChannels — pill «Войти» (как баннер свёрнутого звонка).
 *
 * Действия: navigate('channel', { channelId }), при открытой моб. панели — closeMobile;
 * иконка типа (user / users); шестерёнка:
 * группы — sync.channel_edit, личные — platform.user_info.
 */

import { joinCall } from '../_helpers/call-actions.js';
import type { SyncPresenceSlice } from '../events/sync.types.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import type { ResourceController, ControllerFor, OpController } from '@platform/lib/base/use-resource.js';
import { html, css } from 'lit';
import { chatBadges, chatBadgeStyles, chatShortcut, chatShortcutStyles } from './sync-chat-shortcut.js';
import type {CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult} from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import type { AuthUser } from '@platform/lib/events/reducers/auth.js';
import type { ChannelRead } from '@platform/lib/events/wire/sync.gen.js';
import '@platform/lib/components/platform-icon.js';
import { resolveChannelTitle, supportIdentity } from '../_helpers/sync-id-resolvers.js';
import { UserAvatar } from '@platform/lib/components/user-avatar.js';
import { chatAvatarStyles, chatPerson, employeeBadge, renderChannelAvatar } from './_helpers/sync-chat-avatar.js';
import { activityTime, supportCaption } from './_helpers/sync-channel-display.js';
import { getTypingIndicatorLine } from '../_helpers/sync-typing.js';

function isSyncPresenceSlice(value: unknown): value is SyncPresenceSlice {
    return isPlainRecord(value);
}

export class SyncChannelRow extends PlatformElement {
    static override properties: PropertyDeclarations = {
        compact: { type: Boolean, reflect: true },
        channel: { type: Object },
        /** Режим выбора в модалке (клик не ведёт в канал, без шестерёнки и «Войти»). */
        pickMode: { type: Boolean, attribute: 'pick-mode' },
    };
    declare compact: boolean;
    declare channel: ChannelRead | null;
    declare pickMode: boolean;

    static override styles: CSSResultGroup = css`
        :host {
            display: flex;
            min-width: 0;
            align-items: center;
            padding: var(--space-3);
            margin: 0;
            border-radius: var(--radius-xl);
            cursor: pointer;
            position: relative;
            box-sizing: border-box;
            border: 1px solid transparent;
            transition: background var(--motion-duration-micro), border-color var(--motion-duration-micro);
        }
        :host(:hover) { background: var(--glass-tint-medium); }
        :host([data-selected]) {
            background: var(--accent-subtle);
            border-color: var(--accent);
        }
        :host([data-selected]) .title,
        :host([data-mention]) .title { color: var(--accent); font-weight: var(--font-semibold); }

        .row-body {
            border-radius: var(--radius-md);
            flex: 1;
            min-width: 0;
            display: flex;
            align-items: center;
            gap: var(--space-3);
        }
        ${chatAvatarStyles}
        .avatar { width: 48px; height: 48px; }
        .support-address {
            color: var(--accent);
            font-size: var(--text-xs);
            overflow-wrap: anywhere;
        }
        .row-body:focus-visible { outline: var(--focus-outline); }
        .text {
            flex: 1;
            min-width: 0;
            display: flex;
            flex-direction: column;
            gap: 2px;
        }
        .row-top {
            display: flex;
            align-items: baseline;
            gap: var(--space-2);
        }
        .identity {
            flex: 1;
            min-width: 0;
            display: flex;
            align-items: center;
            gap: var(--space-1);
        }
        .title {
            min-width: 0;
            font-size: var(--text-base);
            font-weight: var(--font-semibold);
            color: var(--text-primary);
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }
        .time {
            font-size: var(--text-xs);
            color: var(--text-tertiary);
            white-space: nowrap;
            flex-shrink: 0;
        }
        .row-bottom {
            display: flex;
            align-items: center;
            gap: var(--space-2);
            min-width: 0;
        }
        .preview {
            flex: 1;
            min-width: 0;
            font-size: var(--text-sm);
            color: var(--text-secondary);
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }
        .preview.typing { color: var(--accent); font-style: italic; }

        .row-bottom-trail {
            display: inline-flex;
            align-items: center;
            gap: var(--space-2);
            flex-shrink: 0;
        }
        .kind-icon-wrap {
            display: inline-flex;
            align-items: center;
            justify-content: center;
            flex-shrink: 0;
            color: var(--text-tertiary);
            pointer-events: none;
        }
        .kind-icon-wrap--direct {
            color: color-mix(in srgb, var(--accent) 88%, var(--text-primary));
        }
        .kind-icon-wrap--group {
            color: var(--text-secondary);
        }

        .badges {
            display: inline-flex;
            align-items: center;
            gap: var(--space-1);
            flex-shrink: 0;
        }
        .call-pill {
            display: inline-flex;
            align-items: center;
            gap: 4px;
            padding: 3px 10px;
            border-radius: var(--radius-full);
            border: none;
            background: var(--accent-gradient);
            color: var(--text-inverse);
            font-size: var(--text-xs);
            font-weight: var(--font-semibold);
            cursor: pointer;
            box-shadow: 0 1px 4px color-mix(in srgb, var(--accent) 22%, transparent);
        }
        .call-pill:hover {
            filter: brightness(1.06);
        }
        .call-pill:focus-visible {
            outline: var(--focus-outline);
        }

        .gear {
            opacity: 0;
            transition: opacity var(--motion-duration-micro);
            background: transparent;
            border: none;
            color: var(--text-secondary);
            display: grid;
            place-items: center;
            padding: var(--space-1);
            cursor: pointer;
            border-radius: var(--radius-full);
        }
        :host(:hover) .gear, .gear:focus-visible { opacity: 1; }
        .gear:hover { background: var(--glass-tint-medium); color: var(--text-primary); }

        ${chatBadgeStyles}
        ${chatShortcutStyles}
    `;
    private _presenceSel: SelectController<SyncPresenceSlice | undefined>;
    private _accept: OpController;
    private _callUi: ControllerFor<'sync/call_ui'>;
    private _openChannel: SelectController<string | undefined>;
    private _authSel: SelectController<AuthUser | null>;
    private _members: ResourceController;
    private readonly avatar = new UserAvatar(this);

    constructor() {
        super();
        this.compact = false;
        this.channel = null;
        this.pickMode = false;
        this._presenceSel = this.select((s) => isSyncPresenceSlice(s.syncPresence) ? s.syncPresence : undefined);
        this._accept = this.useOp('sync/calls_accept');
        this._callUi = this.useSlice('sync/call_ui');
        this._openChannel = this.select(({ router }) => router.routeKey === 'channel' ? router.params.channelId : undefined);
        this._authSel = this.select((s) => s.auth.user);
        this._members = this.useResource('sync/company_members');
    }

    override updated(changed: PropertyValues<this>): void {
        super.updated(changed);
        const selected = !this.pickMode && this.channel !== null && this._openChannel.value === this.channel.channel_id;
        this.toggleAttribute('data-selected', selected);
        const mention = !!(this.channel && typeof this.channel.mention_unread_count === 'number'
            && this.channel.mention_unread_count > 0);
        this.toggleAttribute('data-mention', mention);
    }

    _onClick() {
        if (this.pickMode) return;
        if (!this.channel) return;
        this.navigate('channel', { channelId: this.channel.channel_id });
    }

    _onJoinCall(callInfo: Record<string, unknown>, e: Event) {
        e.stopPropagation();
        if (this.pickMode) return;
        if (!this.channel || !callInfo || typeof callInfo.call_id !== 'string' || callInfo.call_id === '') {
            return;
        }
        void joinCall(this._callUi, this._accept, callInfo.call_id);
        this.navigate('channel', { channelId: this.channel.channel_id });
    }

    _onGear(e: Event) {
        e.stopPropagation();
        if (this.pickMode) return;
        if (!this.channel) return;
        const ch = this.channel;
        const peer = ch.peer;
        if (ch.type === 'direct' && peer && peer.user_id !== '') {
            this.openLinkedObject({ kind: 'user', id: peer.user_id });
            return;
        }
        if (typeof ch.channel_id === 'string' && ch.channel_id !== '') {
            this.openModal('sync.channel_edit', { channelId: ch.channel_id });
        }
    }

    override render(): TemplateResult {
        if (!this.channel) return html``;
        const support = supportIdentity(this.channel);
        const managed = this.channel.type === 'support';
        const me = this._authSel.value;
        const myUserId = me && typeof me.user_id === 'string' ? me.user_id : '';
        const caption = support && supportCaption(support, myUserId, key => this.t(key));
        const title = managed ? caption?.title ?? this.t('support.unavailable') : resolveChannelTitle(this.channel);
        const peer = this.channel.type === 'direct' ? chatPerson(this.channel.peer, this._members.items) : null;
        const employee = peer?.is_flow_employee;
        const label = employee ? `${title} · ${this.t('sidebar.employee')}` : caption?.label ?? title;
        const avatar = renderChannelAvatar(this.avatar, this.channel, peer, this.compact);
        if (this.compact) {
            return chatShortcut(label, avatar, this._onClick, this.channel);
        }
        const presence = this._presenceSel.value;
        const typingByChannel = presence && presence.typingByChannel ? presence.typingByChannel : null;
        const typingLine = getTypingIndicatorLine({
            typingByChannel,
            channelId: this.channel.channel_id,
            threadId: null,
            myUserId,
            members: this._members.items,
            t: (k: string, v?: Record<string, string | number> | null) => this.t(k, v),
        });
        const callUi = this._callUi.value;
        const activeCall = !this.pickMode && callUi && callUi.activeCallChannels && callUi.activeCallChannels[this.channel.channel_id];
        const previewText = typeof this.channel.last_message_preview === 'string' ? this.channel.last_message_preview : '';
        const lastAtIso = typeof this.channel.last_message_at === 'string' ? this.channel.last_message_at : '';
        const timeLabel = lastAtIso !== '' ? activityTime(lastAtIso, this.platformLocale, this.t('sidebar.time_yesterday')) : '';
        const showGear = !this.pickMode && (peer !== null || this.channel.type !== 'direct');
        const gearTitle = peer
            ? this.t('chat_view.peer_profile_aria')
            : this.t('sidebar.channel_settings_aria');
        const isDirectType = this.channel.type === 'direct';
        const kindIconClass = isDirectType ? 'kind-icon-wrap kind-icon-wrap--direct' : 'kind-icon-wrap kind-icon-wrap--group';
        const kindAria = managed ? caption?.kind ?? title : isDirectType ? this.t('sidebar.meta_direct') : this.t('sidebar.meta_group');
        const kindIconName = managed ? (support?.requester ? 'lock' : 'help') : isDirectType ? 'user' : 'users';
        return html`
            <div class="row-body" @click=${this._onClick} title=${label}
                role=${this.pickMode ? 'presentation' : 'link'} tabindex=${this.pickMode ? -1 : 0}
                aria-label=${label} @keydown=${(e: KeyboardEvent) => {
                    if (e.target === e.currentTarget && e.key === 'Enter') this._onClick();
                }}>
            ${avatar}
            <div class="text">
                <div class="row-top">
                    <span class="identity">
                        <span class="title">${title}</span>
                        ${employee ? employeeBadge(key => this.t(key)) : null}
                    </span>
                    ${timeLabel !== '' ? html`<span class="time">${timeLabel}</span>` : ''}
                </div>
                ${caption ? html`<span class="support-address" dir="auto">${caption.detail}</span>` : null}
                <div class="row-bottom">
                    ${typingLine !== ''
                        ? html`<span class="preview typing">${typingLine}</span>`
                        : html`<span class="preview">${support?.requester && this.channel.last_message_id
                            ? this.t('support.hidden_preview') : managed && !previewText ? this.t('support.empty') : previewText}</span>`}
                    <div class="row-bottom-trail">
                        ${employee ? null : html`<span class=${kindIconClass} title=${kindAria} aria-label=${kindAria} role="img">
                            <platform-icon name=${kindIconName} size="14"></platform-icon>
                        </span>`}
                        <div class="badges">
                            ${activeCall ? html`
                                <button
                                    type="button"
                                    class="call-pill"
                                    @click=${(e: Event) => this._onJoinCall(activeCall, e)}
                                    title=${this.t('sidebar.call_active_title')}
                                >
                                    <platform-icon name="phone" size="10"></platform-icon>
                                    ${this.t('sidebar.call_join')}
                                </button>
                            ` : ''}
                            ${chatBadges(this.channel)}
                            ${showGear ? html`
                                <button
                                    class="gear"
                                    @click=${this._onGear}
                                    title=${gearTitle}
                                    aria-label=${gearTitle}
                                >
                                    <platform-icon name="settings" size="14"></platform-icon>
                                </button>
                            ` : ''}
                        </div>
                    </div>
                </div>
            </div>
            </div>
        `;
    }

}

customElements.define('sync-channel-row', SyncChannelRow);
