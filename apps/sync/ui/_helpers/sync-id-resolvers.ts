import { isPlainRecord } from '@platform/lib/events/payload.js';

/**
 * Хелперы для разрешения id и отображаемых имён в Sync UI.
 *
 * Чистые функции без зависимостей от bus/state. Заменяют любые
 * `a || b` выборы-источника на явные `typeof`-проверки (zero-fallback canon
 * из `frontend.mdc`).
 *
 * Лежат в нейтральном слое `_helpers/`, чтобы быть доступными как из
 * `components/`, так и из `events/resources/` (фабрики), без нарушения
 * слоёв.
 */

/**
 * Отображаемое имя участника: `name` если непустая строка, иначе `user_id`.
 * Возвращает пустую строку если member null/undefined.
 */
export function resolveDisplayName(member: Record<string, unknown> | null | undefined) {
    if (!member || typeof member !== 'object') return '';
    if (typeof member.name === 'string' && member.name !== '') return member.name;
    if (typeof member.display_name === 'string' && member.display_name !== '') return member.display_name;
    if (typeof member.user_id === 'string') return member.user_id;
    return '';
}

export function supportStatusKey(state: unknown) {
    return typeof state === 'string' ? `support.status_${state}` : 'support.status_sent';
}

/** Поддомен различает одноимённые организации. Для компаний без поддомена показываем их ID. */
export function supportIdentity(channel: unknown) {
    if (!isPlainRecord(channel) || channel.type !== 'support') return null;
    const id = typeof channel.company_id === 'string' ? channel.company_id.trim() : '';
    const name = typeof channel.owner_company_name === 'string' ? channel.owner_company_name.trim() : '';
    if (!id || !name) return null;
    const domain = typeof channel.owner_company_subdomain === 'string' ? channel.owner_company_subdomain.trim() : '';
    const address = domain ? `@${domain}` : `#${id}`;
    const requester = typeof channel.support_requester_id === 'string' ? channel.support_requester_id : null;
    const audienceKey = requester ? 'support.private_audience' : id === 'system' ? 'support.internal' : 'support.audience';
    const requesterName = requester && typeof channel.support_requester_name === 'string'
        ? channel.support_requester_name.trim() || requester : requester;
    const title = [name, address, requesterName].filter(Boolean).join(' · ');
    return { id, name, address, requester, requesterName, audienceKey, title };
}

/** Сторона переписки определяется текущим рабочим пространством, даже при двойном членстве. */
export function supportSide(support: ReturnType<typeof supportIdentity>, company: string | null,
    user: unknown, author?: unknown) {
    if (!support || !company || !user) return null;
    if (support.id === company && (!support.requester || support.requester === user)) return 'customer';
    if (company === 'system' && support.requester !== user && author !== user) return 'operator';
    return support.requester && support.requester !== user
        ? {id: 'system', name: 'System'} : {id: support.id, name: support.name};
}

/**
 * Заголовок канала: для `direct` — `peer.display_name | peer.user_id`,
 * иначе — `channel.name | channel.channel_id`. Никогда не undefined.
 */
export function resolveChannelTitle(channel: unknown) {
    if (!isPlainRecord(channel)) return '';
    if (channel.type === 'support') return supportIdentity(channel)?.title ?? '';
    const peer = channel.peer;
    if (channel.type === 'direct' && isPlainRecord(peer)) {
        if (typeof peer.display_name === 'string' && peer.display_name !== '') {
            return peer.display_name;
        }
        if (typeof peer.user_id === 'string') return peer.user_id;
    }
    if (typeof channel.name === 'string' && channel.name !== '') return channel.name;
    if (typeof channel.channel_id === 'string') return channel.channel_id;
    return '';
}

/** Один поиск по адресату в списке чатов и при пересылке. */
export function channelMatchesSearch(channel: Record<string, unknown>, search: string, supportLabel: string) {
    const query = search.trim().toLowerCase();
    if (!query) return true;
    const values = channel.type === 'support'
        ? [resolveChannelTitle(channel), channel.company_id, channel.support_requester_id, supportLabel]
        : [resolveChannelTitle(channel), channel.name];
    return values.some(value => typeof value === 'string' && value.toLowerCase().includes(query));
}
