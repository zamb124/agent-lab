/**
 * Хелперы группировки по дням Sync — группировка ленты сообщений по дням и
 * по «отправитель + соседство по времени» (sender grouping window).
 *
 * Чистые функции; работают с уже отсортированной по `sent_at` лентой.
 */

import { browserTimeZone, calendarToday, formatPlatformDate } from '@platform/lib/utils/format-platform-date.js';
import { dateAt, readInstantMilliseconds } from '@platform/lib/utils/instant.js';
import type { MessageRead } from '@platform/lib/events/wire/sync.gen.js';

const SENDER_WINDOW_MS = 120_000;

/**
 * Возвращает массив [{ kind:'day', label, key }, { kind:'message', message, position }]:
 * label — локализованная строка дня, position — 'first' | 'middle' | 'last' | 'single'.
 */
export type LaneMessage = Record<string, unknown> & Pick<MessageRead, 'message_id' | 'sent_at'> & {
    sender: Pick<MessageRead['sender'], 'user_id'> | null;
};

export type SyncRenderEntry =
    | { kind: 'day'; label: string; key: string }
    | { kind: 'message'; message: LaneMessage; position: string };

export function groupMessagesForRender(messages: readonly LaneMessage[], t: (key: string) => string, locale: string, zone = browserTimeZone()): SyncRenderEntry[] {
    if (!Array.isArray(messages) || messages.length === 0) return [];
    const out: SyncRenderEntry[] = [];
    const today = calendarToday(zone);
    const yesterday = today.subtract({ days: 1 }).toString();
    const rows = messages.map(message => {
        const ms = readInstantMilliseconds(message.sent_at);
        return { message, ms, key: ms === null ? '' : dateAt(ms, zone).toString() };
    });
    for (const [i, row] of rows.entries()) {
        const { message: m, ms, key } = row;
        if (key !== rows[i - 1]?.key && key) {
            const label = today.equals(key) ? t('message_list.today')
                : key === yesterday ? t('message_list.yesterday') : formatPlatformDate(key, locale);
            out.push({ kind: 'day', label, key });
        }
        const adjacent = (other: typeof row | undefined) => !!(
            ms !== null && other && other.ms !== null && key === other.key && m.sender && other.message.sender
            && m.sender.user_id === other.message.sender.user_id
            && Math.abs(ms - other.ms) <= SENDER_WINDOW_MS
        );
        const groupedWithPrev = adjacent(rows[i - 1]);
        const groupedWithNext = adjacent(rows[i + 1]);
        let position = 'single';
        if (groupedWithPrev && groupedWithNext) position = 'middle';
        else if (groupedWithPrev) position = 'last';
        else if (groupedWithNext) position = 'first';
        out.push({ kind: 'message', message: m, position });
    }
    return out;
}

export { SENDER_WINDOW_MS };
