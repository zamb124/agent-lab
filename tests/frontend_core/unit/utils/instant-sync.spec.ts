import { describe, expect, it } from 'vitest';
import ru from '../../../../core/i18n/translations/ru/sync.json';
import type { MessageRead } from '@platform/lib/events/wire/sync.gen.js';
import { groupMessagesForRender } from '../../../../apps/sync/ui/_helpers/sync-day-grouping.js';
import { browserTimeZone } from '@platform/lib/utils/format-platform-date.js';
import { dayLimitUTC } from '@platform/lib/utils/instant.js';

function message(id: string, sent: string, sender = 'user'): MessageRead {
    return {
        channel_id: 'channel', message_id: id, status: 'sent', contents: [], sent_at: sent,
        sender: { user_id: sender, display_name: sender },
    };
}

const labels: Record<string, string> = {
    'message_list.today': ru.message_list.today,
    'message_list.yesterday': ru.message_list.yesterday,
};

function groups(...rows: MessageRead[]): string[] {
    return groupMessagesForRender(rows, key => labels[key]!, 'ru').map(row => row.kind === 'day' ? row.key : row.position);
}

describe('Sync delivery timeline', () => {
    it('separates adjacent messages on different dates for the reader', () => {
        const zone = browserTimeZone();
        expect(groups(
            message('1', dayLimitUTC('2026-01-01', zone, 'last')),
            message('2', dayLimitUTC('2026-01-02', zone, 'first')),
        )).toEqual(['2026-01-01', 'single', '2026-01-02', 'single']);
    });

    it('uses elapsed time across offsets and splits at the sender boundary', () => {
        expect(groups(
            message('1', '2026-01-15T12:00:00Z'),
            message('2', '2026-01-15T17:47:00+05:45'),
            message('3', '2026-01-15T12:02:01Z', 'other'),
            message('4', '2026-01-15T12:04:01.001Z', 'other'),
        ).filter(key => !key.startsWith('2026-'))).toEqual(['first', 'last', 'single', 'single']);
    });

    it('does not assign the browser zone to a broken timestamp', () => {
        expect(groups(message('1', '2026-01-01T12:00:00'))).toEqual(['single']);
    });

    it('uses the same date for the key and its localized heading across midnight in Kathmandu', () => {
        const rows = groupMessagesForRender([
            message('1', '2020-12-19T18:14:59Z'), message('2', '2020-12-19T18:15:01Z'),
        ], key => key, 'ru', 'Asia/Kathmandu');
        expect(rows.map(row => row.kind === 'day' ? [row.key, row.label] : row.position))
            .toEqual([['2020-12-19', '19.12.2020'], 'single', ['2020-12-20', '20.12.2020'], 'single']);
    });

    it('groups consecutive instants across the repeated hour', () => {
        const rows = groupMessagesForRender([
            message('1', '2020-10-25T02:59:59+02:00'), message('2', '2020-10-25T02:00:01+01:00'),
        ], key => key, 'en', 'Europe/Berlin');
        expect(rows.map(row => row.kind === 'day' ? row.key : row.position))
            .toEqual(['2020-10-25', 'first', 'last']);
    });
});
