import { unixSecondsToMilliseconds } from '@platform/lib/utils/utc-clock.js';
import { utcFromMilliseconds } from '@platform/lib/utils/instant.js';
import { describe, it, expect } from 'vitest';
import {
    formatPlatformDate,
    formatPlatformDateTime,
    formatPlatformTime,
    normalizeIsoDateForField,
} from '../../../../core/frontend/static/lib/utils/format-platform-date.js';

describe('formatPlatformDate', () => {
    it('throws на невалидную локаль', () => {
        expect(() => formatPlatformDate(new Date(), '')).toThrow();
        expect(() => formatPlatformDate(new Date(), 'fr')).toThrow();
    });

    it('"—" на невалидную дату', () => {
        expect(formatPlatformDate(null, 'ru')).toBe('—');
        expect(formatPlatformDate('not-a-date', 'ru')).toBe('—');
        expect(formatPlatformDate(NaN, 'ru')).toBe('—');
    });

    it('принимает Date / ISO string / timestamp', () => {
        const date = new Date('2026-05-15T10:30:00Z');
        const fromDate = formatPlatformDate(date, 'ru');
        const fromString = formatPlatformDate('2026-05-15T10:30:00Z', 'ru');
        const fromMs = formatPlatformDate(date.getTime(), 'ru');
        expect(fromDate).toBe(fromString);
        expect(fromDate).toBe(fromMs);
    });

    it('default options — short date', () => {
        const result = formatPlatformDate('2026-05-15T10:30:00Z', 'ru');
        expect(result).toMatch(/\d{2}\.\d{2}\.\d{4}/);
    });
});

describe('formatPlatformDateTime', () => {
    it('форматирует date+time', () => {
        const result = formatPlatformDateTime('2026-05-15T10:30:00Z', 'ru');
        expect(result).toMatch(/\d{2}\.\d{2}\.\d{4}/);
        expect(result).toMatch(/\d{2}:\d{2}/);
    });
});

describe('formatPlatformTime', () => {
    it('только время', () => {
        const result = formatPlatformTime('2026-05-15T10:30:00Z', 'ru');
        expect(result).toMatch(/^\d{2}:\d{2}$/);
    });
});

describe('calendar date and instant are different contracts', () => {
    it('preserves a literal day even west of UTC and on the other side of the date line', () => {
        for (const timeZone of ['America/Los_Angeles', 'Pacific/Kiritimati']) {
            expect(formatPlatformDate('2026-01-01', 'ru', { timeZone })).toBe('01.01.2026');
            expect(formatPlatformDate('2024-02-29', 'ru', { timeZone })).toBe('29.02.2024');
        }
        expect(formatPlatformDate('0001-01-01', 'ru')).toBe('01.01.1');
        expect(formatPlatformDateTime('2026-01-01', 'ru')).toBe('—');
        expect(formatPlatformTime('2026-01-01', 'ru')).toBe('—');
    });

    it('applies the explicitly selected time zone only to instants', () => {
        const input = '2026-12-19T18:25:00.123456Z';
        expect(formatPlatformDateTime(input, 'ru', 'Asia/Kathmandu')).toBe('20.12.2026, 00:10');
        expect(formatPlatformTime(input, 'ru', 'UTC')).toBe('18:25');
        expect(normalizeIsoDateForField(input, 'Asia/Kathmandu')).toBe('2026-12-20');
        expect(normalizeIsoDateForField('2026-12-19', 'Asia/Kathmandu')).toBe('2026-12-19');
    });

    it.each(['2026-02-29', '2026-01-01T12:30', '2026-01-01 12:30:00', '0000-01-01',
        '2026-01-01T12:00:00-00:00', '2026-01-01T12:00:00.1234567Z', '12/31/2026'])(
        'never guesses the zone or repairs the date for %s', input => {
            expect(formatPlatformDate(input, 'ru')).toBe('—');
            expect(formatPlatformDateTime(input, 'en')).toBe('—');
            expect(() => normalizeIsoDateForField(input)).toThrow(RangeError);
        },
    );
    it('accepts only explicit decimal seconds for Play and push timers', () => {
        expect(unixSecondsToMilliseconds('0')).toBe(0);
        expect(utcFromMilliseconds(unixSecondsToMilliseconds('1'))).toBe('1970-01-01T00:00:01.000Z');
        expect(utcFromMilliseconds(unixSecondsToMilliseconds('253402300799'))).toBe('9999-12-31T23:59:59.000Z');
        for (const invalid of [null, 0, '', '01', '-1', ' 10', '1.01', '1e9', '0x10', '253402300800', '1800000000000']) {
            expect(() => unixSecondsToMilliseconds(invalid)).toThrow(RangeError);
        }
    });

    it('uses explicit epoch milliseconds with the API year range', () => {
        expect(utcFromMilliseconds(-1)).toBe('1969-12-31T23:59:59.999Z');
        expect(utcFromMilliseconds(0)).toBe('1970-01-01T00:00:00.000Z');
        expect(utcFromMilliseconds(-62135596800000)).toBe('0001-01-01T00:00:00.000Z');
        expect(utcFromMilliseconds(253402300799999)).toBe('9999-12-31T23:59:59.999Z');
        for (const invalid of [0.1, NaN, Infinity, -62135596800001, 253402300800000]) {
            expect(() => utcFromMilliseconds(invalid)).toThrow(RangeError);
        }
    });
});
