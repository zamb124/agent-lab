/**
 * Хелперы presence Sync — отображение online/last_seen из CompanyMemberRead.
 *
 * Чистые функции. `t` (translator) передаётся аргументом, чтобы helpers
 * оставались UI-нейтральными и тестируемыми.
 */

import { browserTimeZone, calendarToday, formatPlatformDate, formatPlatformTime } from '@platform/lib/utils/format-platform-date.js';
import { dateAt, readInstantMilliseconds } from '@platform/lib/utils/instant.js';

export function findCompanyMember(members: unknown, userId: unknown) {
    if (typeof userId !== 'string' || userId === '') return null;
    if (!Array.isArray(members)) return null;
    for (const member of members) {
        if (member && typeof member === 'object' && member.user_id === userId) {
            return member;
        }
    }
    return null;
}

export function isOnline(member: Record<string, unknown> | null | undefined) {
    return Boolean(member && member.is_online === true);
}

type Translate = (key: string, vars?: Record<string, string | number> | null) => string;

export function getPeerPresenceSubtitle(member: Record<string, unknown> | null | undefined, t: Translate, locale: string) {
    if (!member) return '';
    if (member.is_online === true) return t('presence.online');
    const ms = readInstantMilliseconds(member.last_seen_at);
    if (ms === null) return t('presence.offline');
    const zone = browserTimeZone();
    const time = formatPlatformTime(ms, locale, zone);
    const days = dateAt(ms, zone).until(calendarToday(zone)).days;
    if (days === 0) return t('presence.last_seen_today', { time });
    if (days === 1) return t('presence.last_seen_yesterday', { time });
    const date = formatPlatformDate(ms, locale, { day: '2-digit', month: '2-digit', timeZone: zone });
    return t('presence.last_seen_date', { date, time });
}
