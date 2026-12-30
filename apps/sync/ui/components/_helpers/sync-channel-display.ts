/**
 * Helpers для отображения каналов и пользователей в sync UI.
 *
 * Все выборы-источника — через явные `typeof`-проверки, не `||`-фолбеки
 * (см. `frontend.mdc` — zero-fallback canon).
 */

import { html } from 'lit';
import { initialsFromName, syncAvatarHueVar } from '../../_helpers/sync-hue.js';
import { renderEmptyCollection } from '@platform/lib/components/platform-empty-state.js';
import type { ResourceController } from '@platform/lib/base/use-resource.js';
import { getTypingIndicatorLine } from '../../_helpers/sync-typing.js';
import { findCompanyMember } from '../../_helpers/sync-presence.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';

export function supportAvatar(company: {id: string; name: string}) {
    return html`<span class="avatar pastel-initials" aria-hidden="true" style=${syncAvatarHueVar(company.id)}>
        ${initialsFromName(company.name)}
    </span>`;
}

export function renderChannelListState(
    channels: Pick<ResourceController, 'loading' | 'error' | 'load'>,
    members: ResourceController | null,
    empty: string,
    t: (key: string) => string,
) {
    const error = channels.error ?? members?.error ?? null;
    return renderEmptyCollection({
        loading: error === null && (channels.loading || members?.loading === true),
        error,
    }, {
        icon: 'chat', empty,
        loading: t('sidebar.loading'),
        failed: t('sidebar.load_failed'),
        retry: t('sidebar.retry'),
    }, () => {
        if (channels.error) channels.load();
        if (members?.error) members.load();
    });
}

/**
 * Подзаголовок шапки чата: typing-индикатор / presence DM-собеседника /
 * количество участников / last-message preview.
 *
 * Typing в slice — только user_id + ts (без display_name); имена как в сайдбаре —
 * через getTypingIndicatorLine и members.
 */
export function buildChatSubtitle({
    channel,
    typingByChannel,
    t,
    myUserId,
    members,
}: {
    channel: Record<string, unknown> | null | undefined;
    typingByChannel: Record<string, Record<string, { ts?: unknown; thread_id?: unknown }>> | null | undefined;
    t: (key: string, vars?: Record<string, string | number> | null) => string;
    myUserId: unknown;
    members: ReadonlyArray<Record<string, unknown>> | null | undefined;
}) {
    if (!channel) return '';
    const typingLine = getTypingIndicatorLine({
        typingByChannel,
        channelId: channel.channel_id,
        threadId: null,
        myUserId: typeof myUserId === 'string' ? myUserId : '',
        members: Array.isArray(members) ? members : [],
        t,
    });
    if (typingLine !== '') return typingLine;
    if (channel.type === 'direct' && isPlainRecord(channel.peer)) {
        const member = findCompanyMember(members, channel.peer.user_id);
        if (member && member.is_online === true) return t('chat_header.subtitle_online');
        if (member && typeof member.last_seen_at === 'string' && member.last_seen_at !== '') {
            return t('chat_header.subtitle_last_seen', { at: member.last_seen_at });
        }
        return t('chat_header.subtitle_direct');
    }
    if (typeof channel.last_message_preview === 'string' && channel.last_message_preview !== '') {
        return channel.last_message_preview;
    }
    return '';
}
