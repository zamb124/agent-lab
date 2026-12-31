/**
 * Helpers для отображения каналов и пользователей в sync UI.
 *
 * Все выборы-источника — через явные `typeof`-проверки, не `||`-фолбеки
 * (см. `frontend.mdc` — zero-fallback canon).
 */

import { html } from 'lit';
import type { supportIdentity } from '../../_helpers/sync-id-resolvers.js';
import { initialsFromName, syncAvatarHueVar } from '../../_helpers/sync-hue.js';
import { renderEmptyCollection } from '@platform/lib/components/platform-empty-state.js';
import type { ResourceController } from '@platform/lib/base/use-resource.js';
import { getTypingIndicatorLine } from '../../_helpers/sync-typing.js';
import { browserTimeZone, calendarToday, formatPlatformDate, formatPlatformTime } from '@platform/lib/utils/format-platform-date.js';
import { dateAt, readInstantMilliseconds } from '@platform/lib/utils/instant.js';

export function activityTime(iso: string, locale: string, yesterday: string): string {
    const ms = readInstantMilliseconds(iso);
    if (ms === null) return '';
    const zone = browserTimeZone();
    const days = dateAt(ms, zone).until(calendarToday(zone)).days;
    if (days === 0) return formatPlatformTime(ms, locale, zone);
    if (days === 1) return yesterday;
    const options: Intl.DateTimeFormatOptions = days > 1 && days < 7
        ? { weekday: 'short' } : { day: '2-digit', month: '2-digit' };
    return formatPlatformDate(ms, locale, { ...options, timeZone: zone });
}

/** В своём личном чате адресат — поддержка. Оператору нужен автор и адрес компании. */
export function supportCaption(
    identity: NonNullable<ReturnType<typeof supportIdentity>>, viewerId: string, t: (key:string) => string,
) {
    const own = identity.requester === viewerId;
    const kind = t(identity.requester ? 'support.private' : 'support.open_shared');
    const title = own ? t('support.title') : identity.name;
    const detail = [identity.address, kind, own ? identity.name : identity.requesterName].filter(Boolean).join(' · ');
    const label = [t('support.title'), own ? null : title, detail].filter(Boolean).join(' · ');
    return {title, detail, label, kind};
}

export function supportAudience(
    identity: NonNullable<ReturnType<typeof supportIdentity>>, viewerId: unknown, t: (key:string) => string,
) {
    const target = identity.requester && identity.requester === viewerId ? identity.name : identity.title;
    return html`<platform-icon name=${identity.requester ? 'lock' : 'users'} size="18" aria-hidden="true"></platform-icon>
        <span><strong><bdi>${target}</bdi></strong> · ${t(identity.audienceKey)}</span>`;
}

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
    const error = channels.error ?? (members ? members.error : null);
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
    peer,
    typingByChannel,
    t,
    myUserId,
    members,
}: {
    channel: Record<string, unknown> | null | undefined;
    peer: { is_flow_employee: boolean; online: boolean; lastSeen: string } | null;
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
    if (peer) {
        if (peer.is_flow_employee) return '';
        if (peer.online) return t('chat_header.subtitle_online');
        if (peer.lastSeen) return t('chat_header.subtitle_last_seen', { at: peer.lastSeen });
        return t('chat_header.subtitle_direct');
    }
    if (typeof channel.last_message_preview === 'string' && channel.last_message_preview !== '') {
        return channel.last_message_preview;
    }
    return '';
}
