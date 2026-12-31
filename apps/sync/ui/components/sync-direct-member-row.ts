/**
 * sync-direct-member-row — строка участника компании в DM-секции sidebar.
 *
 * Открывает тот же личный чат, что и кнопка в профиле.
 *
 * Отображает аватар (или цветные инициалы), имя, presence subtitle (online /
 * last seen) и пульсирующий зелёный dot online.
 */

import type { ControllerFor } from '@platform/lib/base/use-resource.js';
import { html, css } from 'lit';
import { chatShortcut, chatShortcutStyles } from './sync-chat-shortcut.js';
import type {CSSResultGroup, PropertyDeclarations, TemplateResult} from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import { resolveDirectChannel } from '@platform/lib/events/resources/sync-direct.resource.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import { chatAvatarStyles, chatPerson, chatSubtitle, renderPersonAvatar } from './_helpers/sync-chat-avatar.js';
import { UserAvatar } from '@platform/lib/components/user-avatar.js';
import { getPeerPresenceSubtitle } from '../_helpers/sync-presence.js';
import '@platform/lib/components/platform-icon.js';

export class SyncDirectMemberRow extends PlatformElement {
    static override properties: PropertyDeclarations = {
        compact: { type: Boolean, reflect: true },
        member: { type: Object },
    };
    declare compact: boolean;
    declare member: Record<string, unknown> | null;

    static override styles: CSSResultGroup = css`
        :host {
            display: block;
            position: relative;
        }
        .row-inner {
            display: flex;
            align-items: center;
            gap: var(--space-2);
            padding: var(--space-1) var(--space-2);
            border-radius: var(--radius-sm);
            cursor: pointer;
            box-sizing: border-box;
        }
        .row-inner:hover {
            background: var(--glass-tint-medium);
        }
        ${chatAvatarStyles}
        .row-inner:focus-visible { outline: var(--focus-outline); outline-offset: -2px; }
        @media (pointer: coarse), (hover: none) {
            .row-inner { min-height: var(--control-min-tap-target); }
        }
        .text { container: identity / inline-size; flex: 1; min-width: 0; }
        .name {
            font-size: var(--text-sm);
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }
        .subtitle {
            font-size: var(--text-xs);
            color: var(--text-secondary);
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }

        ${chatShortcutStyles}
    `;
    private _channels: ControllerFor<'sync/channels'>;
    private readonly avatar = new UserAvatar(this);
    private direct?: ControllerFor<'sync/direct'>;

    constructor() {
        super();
        this.compact = false;
        this.member = null;
        this._channels = this.useResource('sync/channels');
    }

    async _onClick() {
        const peerId = this.member?.user_id;
        if (typeof peerId !== 'string' || !peerId || this.direct?.busy) return;
        const existing = this._channels.items.find(channel => channel.type === 'direct'
            && isPlainRecord(channel.peer) && channel.peer.user_id === peerId);
        const channelId = existing?.channel_id ?? await resolveDirectChannel(this.direct ??= this.useOp('sync/direct'), peerId);
        if (typeof channelId === 'string' && channelId && this.member?.user_id === peerId) {
            this.navigate('channel', {channelId});
        }
    }

    override render(): TemplateResult {
        const member = chatPerson(this.member);
        if (!member) return html``;
        const employee = member.is_flow_employee;
        const avatar = renderPersonAvatar(this.avatar, member, { compact: this.compact, presence: true });
        const label = employee ? `${member.name} · ${this.t('sidebar.employee')}` : member.name;
        if (this.compact) return chatShortcut(label, avatar, this._onClick);
        const subtitle = employee ? undefined
            : getPeerPresenceSubtitle(this.member, (k, v) => this.t(k, v), this.platformLocale);
        return html`
            <div class="row-inner" role="link" tabindex="0" aria-label=${label} @click=${this._onClick}
                @keydown=${(event: KeyboardEvent) => { if (event.key === 'Enter') void this._onClick(); }}>
                ${avatar}
                <div class="text">
                    <div class="name">${member.name}</div>
                    ${chatSubtitle(subtitle, member, key => this.t(key))}
                </div>
            </div>
        `;
    }
}

customElements.define('sync-direct-member-row', SyncDirectMemberRow);
